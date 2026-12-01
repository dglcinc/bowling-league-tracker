# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright David Lewis
"""
Score entry routes: weekly matchup entry, blind management, points calculation.
"""

from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from models import (db, Season, Week, ScheduleEntry, MatchupEntry,
                    TeamPoints, Roster, Bowler, TournamentEntry, Team,
                    BanquetConfig, BanquetAttendee, EXTRA_MATCHUP_NUM)
from calculations import (score_matchup, score_position_night, calculate_handicap,
                          handicap_from_tonight,
                          get_weekly_prizes, get_team_standings, get_matchup_breakdown,
                          get_position_night_breakdown, get_bowler_stats,
                          get_hr_qualifiers, get_hr_past_champions,
                          entry_handicap, entry_total_wood, get_bowler_entries_bulk,
                          auto_assign_position_night)
from extensions import cache
from snapshots import save_snapshot
from config import Config

entry_bp = Blueprint('entry', __name__)



@entry_bp.route('/')
def index():
    active = Season.query.filter_by(is_active=True).first()
    if not active:
        flash('No active season. Create one in Admin.', 'warning')
        return redirect(url_for('admin.seasons'))
    return redirect(url_for('entry.week_list', season_id=active.id))


@entry_bp.route('/season/<int:season_id>')
def week_list(season_id):
    season = Season.query.get_or_404(season_id)
    weeks = Week.query.filter_by(season_id=season_id).order_by(Week.week_num).all()
    return render_template('entry/week_list.html', season=season, weeks=weeks,
                           tournament_labels=season.tournament_labels)


@entry_bp.route('/season/<int:season_id>/week/<int:week_num>/cancel', methods=['POST'])
def toggle_cancelled(season_id, week_num):
    week = Week.query.filter_by(season_id=season_id, week_num=week_num).first_or_404()
    week.is_cancelled = not week.is_cancelled
    db.session.commit()
    status = 'cancelled' if week.is_cancelled else 'uncancelled'
    flash(f'Week {week_num} {status}.', 'success')
    return redirect(url_for('entry.week_entry', season_id=season_id, week_num=week_num))


@entry_bp.route('/season/<int:season_id>/week/<int:week_num>')
def week_entry(season_id, week_num):
    season = Season.query.get_or_404(season_id)
    week = Week.query.filter_by(season_id=season_id, week_num=week_num).first_or_404()

    # Get all 4 matchups for this week
    matchups = (ScheduleEntry.query
                .filter_by(season_id=season_id, week_num=week_num)
                .order_by(ScheduleEntry.matchup_num)
                .all())

    # For each matchup, gather existing entries and active roster for each team
    matchup_data = []
    for sched in matchups:
        for team in [sched.team1, sched.team2]:
            if team is None:
                continue
            entries = (MatchupEntry.query
                       .filter_by(season_id=season_id, week_num=week_num,
                                  matchup_num=sched.matchup_num, team_id=team.id)
                       .all())
            # Active roster for this team, sorted by last name
            roster = (Roster.query
                      .filter_by(season_id=season_id, team_id=team.id, active=True)
                      .join(Bowler)
                      .order_by(Bowler.last_name)
                      .all())
            matchup_data.append({
                'sched': sched,
                'team': team,
                'entries': entries,
                'roster': roster,
            })

    extra_entries = (MatchupEntry.query
                     .filter_by(season_id=season_id, week_num=week_num,
                                matchup_num=EXTRA_MATCHUP_NUM)
                     .order_by(MatchupEntry.id)
                     .all())

    # Weekly team points (shown whether entered or partially entered)
    teams_all = Team.query.filter_by(season_id=season_id).order_by(Team.number).all()
    wk_pts_raw = TeamPoints.query.filter_by(season_id=season_id, week_num=week_num).all()
    wk_pts_by_team = {}
    for tp in wk_pts_raw:
        wk_pts_by_team[tp.team_id] = wk_pts_by_team.get(tp.team_id, 0) + tp.points_earned
    weekly_team_pts = sorted(
        [{'team': t, 'points': wk_pts_by_team.get(t.id, 0)} for t in teams_all],
        key=lambda x: x['points'], reverse=True
    )

    # Points per matchup: {matchup_num: {team_id: points}}
    pts_by_matchup = {}
    for tp in wk_pts_raw:
        pts_by_matchup.setdefault(tp.matchup_num, {})[tp.team_id] = tp.points_earned

    # Per-matchup game breakdown for display
    breakdown_by_matchup = {}
    breakdown_by_pairing = {}
    if week.is_position_night:
        for pnum in [1, 2]:
            bd = get_position_night_breakdown(season_id, week_num, pnum)
            if bd:
                breakdown_by_pairing[pnum] = bd
    else:
        for sched in matchups:
            bd = get_matchup_breakdown(season_id, week_num, sched.matchup_num)
            if bd:
                breakdown_by_matchup[sched.matchup_num] = bd

    # Prev / next week navigation
    all_week_nums = [w.week_num for w in
                     Week.query.filter_by(season_id=season_id).order_by(Week.week_num).all()]
    wk_idx = all_week_nums.index(week_num) if week_num in all_week_nums else -1
    prev_week_num = all_week_nums[wk_idx - 1] if wk_idx > 0 else None
    next_week_num = all_week_nums[wk_idx + 1] if wk_idx >= 0 and wk_idx < len(all_week_nums) - 1 else None

    # Recon summary (only if week is entered)
    recon = None
    if week.is_entered:
        # Extra-lane bowlers are not on any score sheet, so they stay out of the recon
        all_entries = (MatchupEntry.query.filter_by(season_id=season_id, week_num=week_num)
                       .filter(MatchupEntry.matchup_num != EXTRA_MATCHUP_NUM).all())
        bowler_ids = {e.bowler_id for e in all_entries if not e.is_blind and e.bowler_id}
        ebowler = get_bowler_entries_bulk(bowler_ids, season_id)
        player_count = sum(1 for e in all_entries if not e.is_blind)
        blind_games  = sum(e.game_count for e in all_entries if e.is_blind)
        total_wood   = sum(entry_total_wood(e, season, season_id, week_num, ebowler)
                           for e in all_entries)
        prizes = get_weekly_prizes(season_id, week_num) if not week.tournament_type else None
        recon = {'player_count': player_count, 'blind_games': blind_games,
                 'total_wood': total_wood, 'prizes': prizes}

    # Tournament score summary for individual post-season events
    tournament_entries = []
    tournament_rankings = []
    if week.tournament_type and week.tournament_type != 'club_championship':  # noqa: individual types
        tournament_entries = (TournamentEntry.query
                              .filter_by(season_id=season_id, week_num=week_num)
                              .join(Bowler, TournamentEntry.bowler_id == Bowler.id, isouter=True)
                              .order_by(Bowler.last_name)
                              .all())
        # Build ranked list sorted by score descending
        use_hcp = (week.tournament_type != 'indiv_scratch')
        scored = [(e.total_with_hcp if use_hcp else e.total_scratch, e) for e in tournament_entries
                  if e.games]
        scored.sort(key=lambda x: -x[0])
        rank = 1
        for i, (score, e) in enumerate(scored):
            if i > 0 and score == scored[i - 1][0]:
                r = tournament_rankings[-1]['rank']
            else:
                r = rank
            tournament_rankings.append({'entry': e, 'score': score, 'rank': r})
            rank += 1

    return render_template('entry/week_entry.html',
                           season=season, week=week,
                           matchups=matchups,
                           matchup_data=matchup_data,
                           extra_entries=extra_entries,
                           recon=recon,
                           weekly_team_pts=weekly_team_pts,
                           pts_by_matchup=pts_by_matchup,
                           breakdown_by_matchup=breakdown_by_matchup,
                           breakdown_by_pairing=breakdown_by_pairing,
                           prev_week_num=prev_week_num,
                           next_week_num=next_week_num,
                           tournament_labels=season.tournament_labels,
                           tournament_entries=tournament_entries,
                           tournament_rankings=tournament_rankings)


@entry_bp.route('/season/<int:season_id>/week/<int:week_num>/clear-tournament-entries', methods=['POST'])
def clear_tournament_entries(season_id, week_num):
    from flask_login import current_user
    if not current_user.is_editor:
        abort(403)
    week = Week.query.filter_by(season_id=season_id, week_num=week_num).first_or_404()
    if week.tournament_type == 'club_championship':
        MatchupEntry.query.filter_by(season_id=season_id, week_num=week_num).delete()
        TeamPoints.query.filter_by(season_id=season_id, week_num=week_num).delete()
    else:
        TournamentEntry.query.filter_by(season_id=season_id, week_num=week_num).delete()
    week.is_entered = False
    db.session.commit()
    flash(f'Tournament entries for week {week_num} cleared.', 'info')
    return redirect(url_for('entry.week_entry', season_id=season_id, week_num=week_num))


@entry_bp.route('/season/<int:season_id>/week/<int:week_num>/generate-test-entries', methods=['POST'])
def generate_test_entries(season_id, week_num):
    from flask_login import current_user
    if not current_user.is_editor:
        abort(403)
    import random
    season = Season.query.get_or_404(season_id)
    week = Week.query.filter_by(season_id=season_id, week_num=week_num).first_or_404()

    if not week.tournament_type:
        flash('Test entries only apply to post-season tournament weeks.', 'warning')
        return redirect(url_for('entry.week_entry', season_id=season_id, week_num=week_num))

    if week.tournament_type == 'club_championship':
        # Clear and regenerate MatchupEntry rows from the schedule
        MatchupEntry.query.filter_by(season_id=season_id, week_num=week_num).delete()
        TeamPoints.query.filter_by(season_id=season_id, week_num=week_num).delete()
        schedules = ScheduleEntry.query.filter_by(season_id=season_id, week_num=week_num).all()
        count = 0
        for sched in schedules:
            for team_id in (sched.team1_id, sched.team2_id):
                bowlers = (Roster.query
                           .filter_by(season_id=season_id, team_id=team_id, active=True)
                           .all())
                for r in bowlers:
                    games = [random.randint(130, 220) for _ in range(3)]
                    db.session.add(MatchupEntry(
                        season_id=season_id,
                        week_num=week_num,
                        matchup_num=sched.matchup_num,
                        team_id=team_id,
                        bowler_id=r.bowler_id,
                        game1=games[0],
                        game2=games[1],
                        game3=games[2],
                    ))
                    count += 1
        week.is_entered = True
        db.session.commit()
        flash(f'Generated test entries for {count} bowler slots.', 'success')
        return redirect(url_for('entry.week_entry', season_id=season_id, week_num=week_num))

    # Individual tournament (indiv_scratch, indiv_hcp_1, indiv_hcp_2)
    TournamentEntry.query.filter_by(season_id=season_id, week_num=week_num).delete()

    is_harry = week.tournament_type == 'indiv_scratch'
    num_games = 5 if is_harry else 3

    roster = (Roster.query
              .filter_by(season_id=season_id, active=True)
              .join(Bowler)
              .order_by(Bowler.last_name)
              .all())

    for r in roster:
        hcp = 0 if is_harry else calculate_handicap(r.bowler_id, season_id, week_num)
        games = [random.randint(130, 220) for _ in range(num_games)]
        db.session.add(TournamentEntry(
            season_id=season_id,
            week_num=week_num,
            bowler_id=r.bowler_id,
            handicap=hcp,
            game1=games[0],
            game2=games[1],
            game3=games[2],
            game4=games[3] if num_games > 3 else None,
            game5=games[4] if num_games > 4 else None,
        ))

    week.is_entered = True
    db.session.commit()
    flash(f'Generated test entries for {len(roster)} bowlers.', 'success')
    return redirect(url_for('entry.week_entry', season_id=season_id, week_num=week_num))



@entry_bp.route('/season/<int:season_id>/week/<int:week_num>/matchup/<int:matchup_num>',
                methods=['GET', 'POST'])
def matchup_entry(season_id, week_num, matchup_num):
    """Score entry for one matchup (one lane pair)."""
    season = Season.query.get_or_404(season_id)
    week = Week.query.filter_by(season_id=season_id, week_num=week_num).first_or_404()
    sched = ScheduleEntry.query.filter_by(
        season_id=season_id, week_num=week_num, matchup_num=matchup_num
    ).first_or_404()

    teams = [sched.team1, sched.team2]

    if request.method == 'POST':
        # Delete existing entries for this matchup (re-entry overwrites)
        MatchupEntry.query.filter_by(
            season_id=season_id, week_num=week_num, matchup_num=matchup_num
        ).delete()
        TeamPoints.query.filter_by(
            season_id=season_id, week_num=week_num, matchup_num=matchup_num
        ).delete()

        for team in teams:
            side = 'A' if team.id == sched.team1_id else 'B'
            # Process each player row submitted for this team
            row_keys = [k for k in request.form if k.startswith(f't{team.number}_row_')]
            row_indices = sorted(set(
                int(k.split('_row_')[1].split('_')[0]) for k in row_keys
            ))

            for i in row_indices:
                prefix = f't{team.number}_row_{i}_'
                bowler_id_str = request.form.get(f'{prefix}bowler_id', '').strip()
                is_blind = (bowler_id_str == 'BLIND')
                bowler_id = int(bowler_id_str) if (bowler_id_str and not is_blind
                                                    and bowler_id_str.isdigit()) else None

                # Skip completely empty rows
                games = []
                for g in range(1, 7):
                    val = request.form.get(f'{prefix}game{g}', '').strip()
                    games.append(int(val) if val.isdigit() else None)

                if not is_blind and bowler_id is None:
                    continue  # blank row

                entry = MatchupEntry(
                    season_id=season_id,
                    week_num=week_num,
                    matchup_num=matchup_num,
                    team_id=team.id,
                    bowler_id=bowler_id,
                    is_blind=is_blind,
                    lane_side=side,
                    game1=games[0], game2=games[1], game3=games[2],
                    game4=games[3], game5=games[4], game6=games[5],
                )
                db.session.add(entry)

        db.session.flush()

        # Calculate and save points
        if week.is_position_night:
            # Calculate first, then atomically replace — avoids an empty-points window
            # if score_position_night raises. Points are per-week for position nights
            # (all matchups together), so any save replaces the full set.
            pts = score_position_night(season_id, week_num)
            TeamPoints.query.filter_by(season_id=season_id, week_num=week_num).delete()
            for team_id, points in pts.items():
                tp = TeamPoints(
                    season_id=season_id, week_num=week_num,
                    matchup_num=matchup_num, team_id=team_id,
                    points_earned=points
                )
                db.session.add(tp)
        else:
            result = score_matchup(season_id, week_num, matchup_num)
            for team in teams:
                pts = result.get(team.id, 0)
                is_forfeit = result.get('forfeit') is not None
                tp = TeamPoints(
                    season_id=season_id, week_num=week_num,
                    matchup_num=matchup_num, team_id=team.id,
                    points_earned=pts,
                    is_forfeit=is_forfeit,
                )
                db.session.add(tp)

        db.session.commit()

        # If the next week is an un-entered position night, update its lane assignments
        next_pos = Week.query.filter_by(
            season_id=season_id, week_num=week_num + 1,
            is_position_night=True, is_entered=False
        ).first()
        if next_pos:
            auto_assign_position_night(season_id, week_num + 1)
            db.session.commit()

        # Mark week as entered if all matchups are done
        all_matchups = ScheduleEntry.query.filter_by(
            season_id=season_id, week_num=week_num
        ).count()
        entered_matchups = (TeamPoints.query
                            .filter_by(season_id=season_id, week_num=week_num)
                            .with_entities(TeamPoints.matchup_num)
                            .distinct()
                            .count())
        if entered_matchups >= all_matchups:
            week.is_entered = True
            db.session.commit()
            cache.clear()
            try:
                save_snapshot(season_id, week_num, Config.SNAPSHOT_DIR)
            except Exception as e:
                flash(f'Snapshot error (scores saved): {e}', 'warning')

        flash(f'Matchup {matchup_num} scores saved.', 'success')
        return redirect(url_for('entry.week_entry', season_id=season_id, week_num=week_num))

    # GET: build form data
    existing = (MatchupEntry.query
                .filter_by(season_id=season_id, week_num=week_num, matchup_num=matchup_num)
                .all())

    # Group by team
    team_entries = {t.id: [] for t in teams}
    for e in existing:
        team_entries[e.team_id].append(e)

    # For each team, also get current handicaps for display
    roster_data = {}
    for team in teams:
        roster = (Roster.query
                  .filter_by(season_id=season_id, team_id=team.id, active=True)
                  .join(Bowler)
                  .order_by(Bowler.last_name)
                  .all())
        for r in roster:
            hcp = calculate_handicap(r.bowler_id, season_id, week_num)
            roster_data[r.bowler_id] = {
                'handicap': hcp, 'roster': r,
                'tonight': handicap_from_tonight(r.bowler_id, season_id, week_num),
            }

    breakdown = get_matchup_breakdown(season_id, week_num, matchup_num)
    return render_template('entry/matchup_entry.html',
                           season=season, week=week, sched=sched,
                           teams=teams, team_entries=team_entries,
                           roster_data=roster_data, breakdown=breakdown,
                           tournament_labels=season.tournament_labels)


def _rescore_saved_points(season_id, week_num, is_position_night):
    """
    Recompute the week's stored TeamPoints in place. Extra-lane games never
    add pins to a team, but they change tonight's average for a new bowler
    without a prior handicap, and with it that bowler's handicap on the
    matchup sheet.
    """
    rows = TeamPoints.query.filter_by(season_id=season_id, week_num=week_num).all()
    if not rows:
        return
    if is_position_night:
        pts = score_position_night(season_id, week_num)
        for tp in rows:
            tp.points_earned = pts.get(tp.team_id, tp.points_earned)
        return
    results = {}
    for tp in rows:
        if tp.matchup_num not in results:
            results[tp.matchup_num] = score_matchup(season_id, week_num, tp.matchup_num)
        result = results[tp.matchup_num]
        tp.points_earned = result.get(tp.team_id, 0)
        tp.is_forfeit = result.get('forfeit') is not None


@entry_bp.route('/season/<int:season_id>/week/<int:week_num>/extras',
                methods=['GET', 'POST'])
def extra_entry(season_id, week_num):
    """
    Score entry for bowlers who bowl individually on an extra lane when a team
    has more than 8 bowlers. Stored as MatchupEntry rows with
    matchup_num=EXTRA_MATCHUP_NUM: the games count toward averages, handicaps
    and weekly prizes, but no schedule row has that number, so they never
    affect game points, series points or matchup wood.

    A bowler can rotate between a matchup and the extra lane, so the pick list
    is every active bowler, and each game goes in the slot it was bowled in.
    """
    season = Season.query.get_or_404(season_id)
    week = Week.query.filter_by(season_id=season_id, week_num=week_num).first_or_404()
    if week.tournament_type:
        flash('Extra bowlers apply only to regular weeks and position nights.', 'warning')
        return redirect(url_for('entry.week_entry', season_id=season_id, week_num=week_num))

    roster = (Roster.query
              .filter_by(season_id=season_id, active=True)
              .join(Bowler)
              .order_by(Bowler.last_name, Bowler.first_name)
              .all())

    if request.method == 'POST':
        team_by_bowler = {r.bowler_id: r.team_id for r in
                          Roster.query.filter_by(season_id=season_id).all()}
        MatchupEntry.query.filter_by(
            season_id=season_id, week_num=week_num, matchup_num=EXTRA_MATCHUP_NUM
        ).delete()

        row_indices = sorted(set(
            int(k[len('x_row_'):].split('_')[0])
            for k in request.form if k.startswith('x_row_')
        ))
        saved = []
        for i in row_indices:
            prefix = f'x_row_{i}_'
            bowler_id_str = request.form.get(f'{prefix}bowler_id', '').strip()
            if not bowler_id_str.isdigit():
                continue  # blank row
            bowler_id = int(bowler_id_str)
            team_id = team_by_bowler.get(bowler_id)
            if team_id is None:
                continue  # not on this season's roster
            games = []
            for g in range(1, 7):
                val = request.form.get(f'{prefix}game{g}', '').strip()
                games.append(int(val) if val.isdigit() else None)
            entry = MatchupEntry(
                season_id=season_id, week_num=week_num,
                matchup_num=EXTRA_MATCHUP_NUM, team_id=team_id,
                bowler_id=bowler_id, is_blind=False,
                game1=games[0], game2=games[1], game3=games[2],
                game4=games[3], game5=games[4], game6=games[5],
            )
            db.session.add(entry)
            saved.append(entry)

        db.session.flush()
        _rescore_saved_points(season_id, week_num, week.is_position_night)
        db.session.commit()

        # Flag a game slot filled both here and in a matchup (rotation entered
        # in the wrong column). Both games are kept; the warning asks for a fix.
        clashes = []
        for e in saved:
            others = (MatchupEntry.query
                      .filter_by(season_id=season_id, week_num=week_num, bowler_id=e.bowler_id)
                      .filter(MatchupEntry.matchup_num != EXTRA_MATCHUP_NUM)
                      .all())
            for o in others:
                dup = [g for g in range(1, 7)
                       if getattr(e, f'game{g}') is not None and getattr(o, f'game{g}') is not None]
                if dup:
                    clashes.append(f"{e.bowler.last_name} (G{', G'.join(map(str, dup))} "
                                   f"also in matchup {o.matchup_num})")
        if clashes:
            flash('Same game entered twice: ' + '; '.join(clashes)
                  + '. Each game should be in only one place.', 'warning')

        if week.is_entered:
            cache.clear()
            try:
                save_snapshot(season_id, week_num, Config.SNAPSHOT_DIR)
            except Exception as e:
                flash(f'Snapshot error (scores saved): {e}', 'warning')

        flash(f'Extra bowler scores saved ({len(saved)}).', 'success')
        return redirect(url_for('entry.week_entry', season_id=season_id, week_num=week_num))

    existing = (MatchupEntry.query
                .filter_by(season_id=season_id, week_num=week_num, matchup_num=EXTRA_MATCHUP_NUM)
                .order_by(MatchupEntry.id)
                .all())
    ebowler = get_bowler_entries_bulk({r.bowler_id for r in roster}, season_id)
    roster_data = {
        r.bowler_id: {'handicap': calculate_handicap(r.bowler_id, season_id, week_num,
                                                     ebowler.get(r.bowler_id)),
                      'roster': r}
        for r in roster
    }
    return render_template('entry/extra_entry.html',
                           season=season, week=week,
                           existing=existing, roster_data=roster_data,
                           tournament_labels=season.tournament_labels)


@entry_bp.route('/season/<int:season_id>/week/<int:week_num>/position/<int:pairing_num>',
                methods=['GET', 'POST'])
def position_entry(season_id, week_num, pairing_num):
    """
    Combined score entry for one position-night team pairing.
    pairing_num=1 → matchup_nums 1 & 2 (top-2 teams)
    pairing_num=2 → matchup_nums 3 & 4 (bottom-2 teams)
    """
    season = Season.query.get_or_404(season_id)
    week = Week.query.filter_by(season_id=season_id, week_num=week_num).first_or_404()
    if not week.is_position_night:
        flash('This week is not a position night.', 'warning')
        return redirect(url_for('entry.week_entry', season_id=season_id, week_num=week_num))

    is_club_championship = (week.tournament_type == 'club_championship')
    if is_club_championship:
        matchup_nums = [1, 2]   # one pairing covers both lane pairs
    else:
        matchup_nums = [1, 2] if pairing_num == 1 else [3, 4]

    scheds = (ScheduleEntry.query
              .filter_by(season_id=season_id, week_num=week_num)
              .filter(ScheduleEntry.matchup_num.in_(matchup_nums))
              .order_by(ScheduleEntry.matchup_num)
              .all())
    if not scheds:
        flash('No schedule entries found for this pairing.', 'warning')
        return redirect(url_for('entry.week_entry', season_id=season_id, week_num=week_num))

    team1 = scheds[0].team1
    team2 = scheds[0].team2
    teams = [t for t in [team1, team2] if t is not None]
    if not teams:
        # Club championship: schedule entries have null team assignments; use all season teams
        teams = Team.query.filter_by(season_id=season_id).order_by(Team.number).all()

    if request.method == 'POST':
        # Delete existing entries for both matchups in this pairing
        MatchupEntry.query.filter(
            MatchupEntry.season_id == season_id,
            MatchupEntry.week_num == week_num,
            MatchupEntry.matchup_num.in_(matchup_nums)
        ).delete(synchronize_session=False)

        for sched in scheds:
            mnum = sched.matchup_num
            for team in teams:
                side = 'A' if team.id == sched.team1_id else 'B'
                prefix_base = f'm{mnum}_t{team.number}_row_'
                row_keys = [k for k in request.form if k.startswith(prefix_base)]
                row_indices = sorted(set(
                    int(k[len(prefix_base):].split('_')[0]) for k in row_keys
                ))
                for i in row_indices:
                    prefix = f'm{mnum}_t{team.number}_row_{i}_'
                    bowler_id_str = request.form.get(f'{prefix}bowler_id', '').strip()
                    is_blind = (bowler_id_str == 'BLIND')
                    bowler_id = int(bowler_id_str) if (bowler_id_str and not is_blind
                                                        and bowler_id_str.isdigit()) else None
                    games = []
                    for g in range(1, 7):
                        val = request.form.get(f'{prefix}game{g}', '').strip()
                        games.append(int(val) if val.isdigit() else None)
                    if not is_blind and bowler_id is None:
                        continue
                    db.session.add(MatchupEntry(
                        season_id=season_id, week_num=week_num,
                        matchup_num=mnum, team_id=team.id,
                        bowler_id=bowler_id, is_blind=is_blind, lane_side=side,
                        game1=games[0], game2=games[1], game3=games[2],
                        game4=games[3], game5=games[4], game6=games[5],
                    ))

        db.session.flush()

        # Recalculate position night points (delete all week's points, re-insert once)
        TeamPoints.query.filter_by(season_id=season_id, week_num=week_num).delete()
        pts = score_position_night(season_id, week_num)
        for team_id, points in pts.items():
            db.session.add(TeamPoints(
                season_id=season_id, week_num=week_num,
                matchup_num=matchup_nums[0], team_id=team_id,
                points_earned=points
            ))

        db.session.commit()

        # Club championship has only one pairing; regular position night needs both saved.
        other_matchup_nums = [3, 4] if pairing_num == 1 else [1, 2]
        other_has_entries = is_club_championship or MatchupEntry.query.filter(
            MatchupEntry.season_id == season_id,
            MatchupEntry.week_num == week_num,
            MatchupEntry.matchup_num.in_(other_matchup_nums)
        ).count() > 0
        if other_has_entries:
            week.is_entered = True
            db.session.commit()
            cache.clear()  # bust Records and Bowler Directory caches
            try:
                save_snapshot(season_id, week_num, Config.SNAPSHOT_DIR)
            except Exception as e:
                flash(f'Snapshot error (scores saved): {e}', 'warning')

        flash(f'Position night pairing {pairing_num} scores saved.', 'success')
        return redirect(url_for('entry.week_entry', season_id=season_id, week_num=week_num))

    # GET: load existing entries for both matchups
    existing = {}
    for sched in scheds:
        for team in teams:
            key = (sched.matchup_num, team.id)
            existing[key] = (MatchupEntry.query
                             .filter_by(season_id=season_id, week_num=week_num,
                                        matchup_num=sched.matchup_num, team_id=team.id)
                             .all())

    # Handicaps for all bowlers on these teams
    roster_data = {}
    for team in teams:
        roster = (Roster.query
                  .filter_by(season_id=season_id, team_id=team.id, active=True)
                  .join(Bowler)
                  .order_by(Bowler.last_name)
                  .all())
        for r in roster:
            roster_data[r.bowler_id] = {
                'handicap': calculate_handicap(r.bowler_id, season_id, week_num),
                'roster': r,
                'tonight': handicap_from_tonight(r.bowler_id, season_id, week_num),
            }

    return render_template('entry/position_entry.html',
                           season=season, week=week,
                           pairing_num=pairing_num,
                           scheds=scheds, teams=teams,
                           existing=existing,
                           roster_data=roster_data)


@entry_bp.route('/season/<int:season_id>/week/<int:week_num>/reconcile')
def reconcile(season_id, week_num):
    """Blinds reconciliation view."""
    season = Season.query.get_or_404(season_id)
    week = Week.query.filter_by(season_id=season_id, week_num=week_num).first_or_404()

    entries = (MatchupEntry.query
               .filter_by(season_id=season_id, week_num=week_num)
               .filter(MatchupEntry.matchup_num != EXTRA_MATCHUP_NUM)
               .all())

    bowler_ids = {e.bowler_id for e in entries if not e.is_blind and e.bowler_id}
    ebowler = get_bowler_entries_bulk(bowler_ids, season_id)

    entry_data = []
    for e in entries:
        hcp = entry_handicap(e, season, season_id, week_num, ebowler)
        hcp_wood = entry_total_wood(e, season, season_id, week_num, ebowler)
        entry_data.append({'entry': e, 'hcp': hcp, 'hcp_wood': hcp_wood})

    player_count = sum(1 for e in entries if not e.is_blind)
    blind_games  = sum(e.game_count for e in entries if e.is_blind)
    total_wood   = sum(d['hcp_wood'] for d in entry_data)

    return render_template('entry/reconcile.html',
                           season=season, week=week,
                           player_count=player_count,
                           blind_games=blind_games,
                           total_wood=total_wood,
                           entry_data=entry_data)


# ---------------------------------------------------------------------------
# Tournament entry (indiv_scratch, indiv_hcp_1, indiv_hcp_2, club_championship)
# ---------------------------------------------------------------------------

@entry_bp.route('/season/<int:season_id>/week/<int:week_num>/tournament',
                methods=['GET', 'POST'])
def tournament_entry(season_id, week_num):
    season = Season.query.get_or_404(season_id)
    week = Week.query.filter_by(season_id=season_id, week_num=week_num).first_or_404()
    if not week.tournament_type:
        flash('This week is not a tournament week.', 'warning')
        return redirect(url_for('entry.week_entry', season_id=season_id, week_num=week_num))
    if week.tournament_type == 'banquet':
        return redirect(url_for('entry.banquet_entry', season_id=season_id))

    tt = week.tournament_type
    label = season.tournament_labels.get(tt, tt)

    # indiv_scratch: qualifiers only in main list, past champions in optgroup
    # handicap tournaments: all active bowlers
    if tt == 'indiv_scratch':
        all_bowlers = []  # populated below after qualifiers computed
    else:
        all_bowlers = (Bowler.query
                       .join(Roster, Roster.bowler_id == Bowler.id)
                       .filter(Roster.season_id == season_id, Roster.active == True)
                       .order_by(Bowler.last_name)
                       .all())

    num_games = 5 if tt == 'indiv_scratch' else 3
    use_handicap = (tt != 'indiv_scratch')

    if request.method == 'POST':
        # Delete existing entries for this tournament week
        TournamentEntry.query.filter_by(
            season_id=season_id, week_num=week_num
        ).delete()

        any_scores = False
        for key in request.form:
            if not key.startswith('bowler_'):
                continue
            row_id = key[len('bowler_'):]
            bowler_val = request.form.get(f'bowler_{row_id}', '').strip()
            if not bowler_val:
                continue

            games = []
            for g in range(1, num_games + 1):
                val = request.form.get(f'game{g}_{row_id}', '').strip()
                games.append(int(val) if val.isdigit() else None)
            if any(g is not None for g in games):
                any_scores = True

            hcp = 0
            if use_handicap:
                hcp_val = request.form.get(f'hcp_{row_id}', '').strip()
                hcp = int(hcp_val) if hcp_val.isdigit() else 0

            if bowler_val == 'WRITE_IN':
                guest = request.form.get(f'guest_name_{row_id}', '').strip()
                if not guest:
                    continue
                te = TournamentEntry(
                    season_id=season_id, week_num=week_num,
                    guest_name=guest, handicap=hcp,
                    game1=games[0] if len(games) > 0 else None,
                    game2=games[1] if len(games) > 1 else None,
                    game3=games[2] if len(games) > 2 else None,
                    game4=games[3] if len(games) > 3 else None,
                    game5=games[4] if len(games) > 4 else None,
                )
            else:
                bowler_id = int(bowler_val)
                if use_handicap and hcp == 0:
                    hcp = calculate_handicap(bowler_id, season_id, week_num)
                te = TournamentEntry(
                    season_id=season_id, week_num=week_num,
                    bowler_id=bowler_id, handicap=hcp,
                    game1=games[0] if len(games) > 0 else None,
                    game2=games[1] if len(games) > 1 else None,
                    game3=games[2] if len(games) > 2 else None,
                    game4=games[3] if len(games) > 3 else None,
                    game5=games[4] if len(games) > 4 else None,
                )
            db.session.add(te)

        db.session.commit()
        if any_scores:
            week.is_entered = True
            db.session.commit()
            cache.clear()
            flash(f'{label} scores saved.', 'success')
        else:
            flash(f'{label} bowlers saved (no scores yet).', 'success')
        return redirect(url_for('entry.week_entry', season_id=season_id, week_num=week_num))

    # GET — load existing entries
    existing = TournamentEntry.query.filter_by(
        season_id=season_id, week_num=week_num
    ).all()

    # Pre-compute handicaps for display
    bowler_handicaps = {}
    for b in all_bowlers:
        bowler_handicaps[b.id] = calculate_handicap(b.id, season_id, week_num)

    past_champions = []
    hr_qualifiers = []
    if tt == 'indiv_scratch':
        all_bowlers, qualifier_ids, hr_qualifiers = get_hr_qualifiers(season_id, week_num)
        past_champions = get_hr_past_champions(exclude_bowler_ids=qualifier_ids)

    return render_template('entry/tournament_entry.html',
                           season=season, week=week, label=label,
                           tournament_type=tt,
                           all_bowlers=all_bowlers,
                           past_champions=past_champions,
                           hr_qualifiers=hr_qualifiers,
                           existing=existing,
                           num_games=num_games,
                           use_handicap=use_handicap,
                           bowler_handicaps=bowler_handicaps)


# ---------------------------------------------------------------------------
# Banquet attendance + payment tracking
# ---------------------------------------------------------------------------

def _ensure_banquet_rows(season_id):
    """Create placeholder BanquetAttendee rows for any active rostered bowler
    that doesn't have one yet (attending='unknown', paid=False). Idempotent.
    No-op if the season has no banquet config or banquet week. Commits new rows.
    """
    config = BanquetConfig.query.filter_by(season_id=season_id).first()
    banquet_week = Week.query.filter_by(
        season_id=season_id, tournament_type='banquet'
    ).first()
    if not banquet_week and not config:
        return
    existing = {a.bowler_id for a in
                BanquetAttendee.query.filter_by(season_id=season_id).all()
                if a.bowler_id}
    active = Roster.query.filter_by(season_id=season_id, active=True).all()
    added = False
    for r in active:
        if r.bowler_id not in existing:
            db.session.add(BanquetAttendee(
                season_id=season_id, bowler_id=r.bowler_id,
                attending='unknown', paid=False))
            added = True
    if added:
        db.session.commit()


def _build_banquet_rows(season_id):
    """Return banquet attendees organized by team for the entry page.

    Returns dict:
      'team_groups': [(team, [(bowler, attendee_or_None), ...]), ...]
                     ordered by team.number, bowlers sorted by last name
      'writeins':    [attendee, ...]
      'extras':      [(bowler, attendee), ...] for bowlers with a row but no
                     longer on the active roster — rendered in an "Other" section
    """
    teams = (Team.query
             .filter_by(season_id=season_id)
             .order_by(Team.number)
             .all())
    active_rosters = (Roster.query
                      .filter_by(season_id=season_id, active=True)
                      .join(Bowler)
                      .order_by(Bowler.last_name, Bowler.first_name)
                      .all())
    attendees = BanquetAttendee.query.filter_by(season_id=season_id).all()
    by_bowler = {a.bowler_id: a for a in attendees if a.bowler_id}
    writeins = sorted([a for a in attendees if not a.bowler_id],
                     key=lambda a: (a.guest_name or '').lower())

    rosters_by_team = {}
    rostered_bowler_ids = set()
    for r in active_rosters:
        rosters_by_team.setdefault(r.team_id, []).append(r)
        rostered_bowler_ids.add(r.bowler_id)

    team_groups = []
    for team in teams:
        rs = rosters_by_team.get(team.id, [])  # already sorted by last_name
        team_groups.append((team, [(r.bowler, by_bowler.get(r.bowler_id)) for r in rs]))

    extra_bowler_ids = [bid for bid in by_bowler if bid not in rostered_bowler_ids]
    extras = []
    if extra_bowler_ids:
        bowlers = (Bowler.query
                   .filter(Bowler.id.in_(extra_bowler_ids))
                   .order_by(Bowler.last_name, Bowler.first_name)
                   .all())
        extras = [(b, by_bowler[b.id]) for b in bowlers]

    return {
        'team_groups': team_groups,
        'writeins': writeins,
        'extras': extras,
    }


@entry_bp.route('/season/<int:season_id>/banquet', methods=['GET'])
def banquet_entry(season_id):
    season = Season.query.get_or_404(season_id)
    config = BanquetConfig.query.filter_by(season_id=season_id).first()
    banquet_week = Week.query.filter_by(
        season_id=season_id, tournament_type='banquet'
    ).first()
    _ensure_banquet_rows(season_id)
    data = _build_banquet_rows(season_id)

    counts = {'yes_paid': 0, 'yes_unpaid': 0, 'no': 0, 'unknown': 0}
    expected_revenue = 0
    def _tally(att):
        if att is None or att.attending == 'unknown':
            counts['unknown'] += 1
        elif att.attending == 'yes':
            counts['yes_paid' if att.paid else 'yes_unpaid'] += 1
        elif att.attending == 'no':
            counts['no'] += 1
    for _team, rs in data['team_groups']:
        for _b, att in rs:
            _tally(att)
    for att in data['writeins']:
        _tally(att)
    for _b, att in data['extras']:
        _tally(att)
    if config and config.price is not None:
        expected_revenue = float(config.price) * (counts['yes_paid'] + counts['yes_unpaid'])

    return render_template('entry/banquet_entry.html',
                           season=season,
                           config=config,
                           banquet_week=banquet_week,
                           team_groups=data['team_groups'],
                           writeins=data['writeins'],
                           extras=data['extras'],
                           counts=counts,
                           expected_revenue=expected_revenue,
                           label=season.tournament_labels.get('banquet', 'End of Season Banquet'))


@entry_bp.route('/season/<int:season_id>/banquet/update', methods=['POST'])
def banquet_update(season_id):
    from flask_login import current_user
    if not current_user.is_editor:
        abort(403)
    Season.query.get_or_404(season_id)

    active_bowler_ids = {
        r.bowler_id for r in
        Roster.query.filter_by(season_id=season_id, active=True).all()
    }

    all_existing = BanquetAttendee.query.filter_by(season_id=season_id).all()
    existing_by_bowler = {a.bowler_id: a for a in all_existing if a.bowler_id}
    existing_by_id = {a.id: a for a in all_existing}

    # Update / create bowler rows
    for bid in active_bowler_ids:
        attending = request.form.get(f'attending_b{bid}')
        if attending not in ('yes', 'no', 'unknown'):
            continue
        paid = request.form.get(f'paid_b{bid}') == '1'
        notes = request.form.get(f'notes_b{bid}', '').strip() or None
        att = existing_by_bowler.get(bid)
        # Skip creating a row if nothing was touched
        if att is None and attending == 'unknown' and not paid and not notes:
            continue
        if att is None:
            att = BanquetAttendee(season_id=season_id, bowler_id=bid)
            db.session.add(att)
        att.attending = attending
        att.paid = paid
        att.notes = notes

    # Existing write-in rows — update or delete
    for att_id, att in list(existing_by_id.items()):
        if att.bowler_id is not None:
            continue
        guest_name = request.form.get(f'guest_w{att_id}', '').strip()
        if not guest_name:
            db.session.delete(att)
            continue
        att.guest_name = guest_name
        attending = request.form.get(f'attending_w{att_id}', 'yes')
        if attending in ('yes', 'no', 'unknown'):
            att.attending = attending
        att.paid = request.form.get(f'paid_w{att_id}') == '1'
        att.notes = request.form.get(f'notes_w{att_id}', '').strip() or None

    # New write-ins (blank rows the page rendered for adding)
    new_names = request.form.getlist('new_guest_name')
    new_attending = request.form.getlist('new_attending')
    new_paid = request.form.getlist('new_paid')
    new_notes = request.form.getlist('new_notes')
    for i, name in enumerate(new_names):
        name = name.strip()
        if not name:
            continue
        attending = new_attending[i] if i < len(new_attending) else 'yes'
        if attending not in ('yes', 'no', 'unknown'):
            attending = 'yes'
        paid = (new_paid[i] == '1') if i < len(new_paid) else False
        notes = (new_notes[i].strip() or None) if i < len(new_notes) else None
        db.session.add(BanquetAttendee(
            season_id=season_id,
            guest_name=name,
            attending=attending,
            paid=paid,
            notes=notes,
        ))

    db.session.commit()
    flash('Banquet attendance saved.', 'success')
    return redirect(url_for('entry.banquet_entry', season_id=season_id))
