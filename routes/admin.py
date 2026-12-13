# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright David Lewis
"""
Admin routes: season setup, roster management, schedule entry, season rollover.
"""

from flask import Blueprint, render_template, request, redirect, url_for, flash, current_app, abort
from models import db, Season, Team, Roster, Bowler, Week, ScheduleEntry, MatchupEntry, LeagueSettings, LinkedAccount, ViewerPermission, TournamentEntry, ClubChampionshipResult, RequestLog, BanquetConfig, BanquetAttendee, EXTRA_MATCHUP_NUM
from extensions import cache
from datetime import date, timedelta
import io

admin_bp = Blueprint('admin', __name__)

# Post-season tournament weeks added after every regular season.
# Keys are generic — display names are configured per season in the seasons table.
_POSTSEASON_WEEKS = [
    ('club_championship', True),   # Club team championship — scored as position night
    ('indiv_scratch',     False),  # Individual scratch championship
    ('indiv_hcp_1',       False),  # Individual handicap tournament 1
    ('indiv_hcp_2',       False),  # Individual handicap tournament 2
    ('banquet',           False),  # End-of-season banquet (attendance + payment tracking)
]


def _add_postseason_weeks(season, num_regular_weeks):
    """Append 4 post-season tournament weeks after the regular season."""
    for offset, (tt, is_pos) in enumerate(_POSTSEASON_WEEKS, start=1):
        wn = num_regular_weeks + offset
        wk = Week(
            season_id=season.id,
            week_num=wn,
            tournament_type=tt,
            is_position_night=is_pos,
        )
        if season.start_date:
            wk.date = season.start_date + timedelta(weeks=wn - 1)
        db.session.add(wk)


# ---------------------------------------------------------------------------
# Seasons
# ---------------------------------------------------------------------------

@admin_bp.route('/seasons')
def seasons():
    all_seasons = Season.query.order_by(Season.name.desc()).all()
    return render_template('admin/seasons.html', seasons=all_seasons)


@admin_bp.route('/seasons/new', methods=['GET', 'POST'])
def new_season():
    if request.method == 'POST':
        name = request.form['name'].strip()
        start_date_str = request.form.get('start_date')
        num_weeks = int(request.form.get('num_weeks', 23))
        half_boundary = int(request.form.get('half_boundary_week', 11))

        if Season.query.filter_by(name=name).first():
            flash(f'Season "{name}" already exists.', 'danger')
            return redirect(url_for('admin.new_season'))

        # Deactivate current active season
        Season.query.filter_by(is_active=True).update({'is_active': False})

        bowling_format = request.form.get('bowling_format', 'single')

        # Default tournament display names from the most recent existing season
        prev = Season.query.order_by(Season.id.desc()).first()
        season = Season(
            name=name,
            num_weeks=num_weeks,
            half_boundary_week=half_boundary,
            is_active=True,
            bowling_format=bowling_format,
            name_club_championship=request.form.get('name_club_championship', '').strip() or (prev.name_club_championship if prev else 'Club Championship'),
            name_indiv_scratch=request.form.get('name_indiv_scratch', '').strip() or (prev.name_indiv_scratch if prev else 'Individual Scratch Championship'),
            name_indiv_hcp_1=request.form.get('name_indiv_hcp_1', '').strip() or (prev.name_indiv_hcp_1 if prev else 'Individual Handicap Tournament 1'),
            name_indiv_hcp_2=request.form.get('name_indiv_hcp_2', '').strip() or (prev.name_indiv_hcp_2 if prev else 'Individual Handicap Tournament 2'),
        )
        if start_date_str:
            season.start_date = date.fromisoformat(start_date_str)

        db.session.add(season)
        db.session.flush()  # get season.id

        # Create 4 default teams with generic names
        for i in range(1, 5):
            tname = request.form.get(f'team{i}_name', '').strip() or f'Team {i}'
            team = Team(season_id=season.id, number=i, name=tname)
            db.session.add(team)

        # Create regular week records
        for wn in range(1, num_weeks + 1):
            wk = Week(
                season_id=season.id,
                week_num=wn,
                is_position_night=(wn in [half_boundary, num_weeks - 1]),
            )
            if season.start_date:
                wk.date = season.start_date + timedelta(weeks=wn - 1)
            db.session.add(wk)

        # Create 4 post-season tournament weeks
        _add_postseason_weeks(season, num_weeks)

        db.session.commit()
        flash(f'Season "{name}" created. Add your roster and schedule next.', 'success')
        return redirect(url_for('admin.season_detail', season_id=season.id))

    return render_template('admin/new_season.html')


@admin_bp.route('/seasons/<int:season_id>', methods=['GET', 'POST'])
def season_detail(season_id):
    season = Season.query.get_or_404(season_id)
    # Cancel on the ad-hoc email review page posts the draft back here, and
    # the Send Email modal reopens holding it. Any other POST is a plain view.
    email_draft = None
    if request.method == 'POST':
        if request.form.get('back_to_compose') != '1':
            return redirect(request.full_path.rstrip('?'))
        email_draft = _email_draft(request.form,
                                   _carry_uploads(request.form, request.files),
                                   from_review=True)
    return _season_page(season, email_draft)


def _season_page(season, email_draft=None):
    """The season manage page. `email_draft` reopens the Send Email modal
    holding it. `send_email` renders this too when it refuses a draft, and
    then the roster filters come from the form's `next` path."""
    from types import SimpleNamespace
    from urllib.parse import parse_qs, urlsplit
    season_id = season.id
    if request.endpoint == 'admin.season_detail':
        page_path = request.full_path.rstrip('?')
    else:
        page_path = _safe_next(season_id)
    page_args = {k: v[0] for k, v in parse_qs(urlsplit(page_path).query).items()}
    teams = Team.query.filter_by(season_id=season_id).order_by(Team.number).all()
    roster_filter = page_args.get('roster_filter', 'active')
    team_filter = page_args.get('team', '')
    team_filter = int(team_filter) if team_filter.isdigit() else None
    if team_filter not in {t.id for t in teams}:
        team_filter = None
    roster_q = (Roster.query
                .filter_by(season_id=season_id)
                .join(Bowler)
                .order_by(Bowler.last_name))
    if roster_filter == 'active':
        roster_q = roster_q.filter(Roster.active == True)
    roster = roster_q.all()

    # In 'all' mode, append bowlers rostered in any prior season but not this
    # one — shown inline as inactive entries with an Add to Roster action.
    if roster_filter == 'all':
        season_bowler_ids = {r.bowler_id for r in roster}
        ever_rostered_ids = {r.bowler_id for r in
                             Roster.query.with_entities(Roster.bowler_id).distinct().all()}
        unrostered_ids = ever_rostered_ids - season_bowler_ids
        if unrostered_ids:
            for b in (Bowler.query
                      .filter(Bowler.id.in_(unrostered_ids))
                      .order_by(Bowler.last_name).all()):
                roster.append(SimpleNamespace(
                    id=None, bowler_id=b.id, bowler=b,
                    team=None, active=False,
                    prior_handicap=None, joined_week=None,
                ))
            roster.sort(key=lambda r: r.bowler.last_name.lower())

    # The invite modal resolves "invite team N" client-side, so give it the
    # whole Active/All set before the team filter narrows the table.
    import json as _json
    roster_map_json = _json.dumps({
        str(r.bowler_id): {
            'last': r.bowler.last_name,
            'first': r.bowler.first_name or '',
            'teamId': str(r.team.id) if r.team else '',
        } for r in roster
    })
    if team_filter is not None:
        roster = [r for r in roster if r.team and r.team.id == team_filter]

    # Build access map: bowler_id → most recent LinkedAccount (for Access column)
    accounts = LinkedAccount.query.filter(
        LinkedAccount.bowler_id.in_([r.bowler_id for r in roster])
    ).all()
    access_map = {}
    for a in accounts:
        existing = access_map.get(a.bowler_id)
        if not existing or (a.last_login and (not existing.last_login or a.last_login > existing.last_login)):
            access_map[a.bowler_id] = a
    sender_email = current_app.config.get('GRAPH_SENDER_EMAIL', '')
    graph_configured = bool(current_app.config.get('GRAPH_CLIENT_ID'))

    # Avg leaders for High Averages email option — use latest entered week
    from calculations import get_bowler_stats, get_latest_entered_week
    latest_week = get_latest_entered_week(season_id)
    avg_leaders_json = '[]'
    if latest_week:
        active_roster = Roster.query.filter_by(season_id=season_id, active=True).join(Bowler).all()
        _leaders = []
        for r in active_roster:
            stats = get_bowler_stats(r.bowler_id, season_id, latest_week.week_num)
            if stats['cumulative_games'] == 0:
                continue
            _leaders.append({
                'bowler_id': r.bowler.id,
                'last_name':  r.bowler.last_name,
                'email':      r.bowler.email or '',
                'games':      stats['cumulative_games'],
                'average':    stats['running_avg'],
                'handicap':   stats['display_handicap'],
            })
        _leaders.sort(key=lambda x: (-x['average'], x['last_name']))
        avg_leaders_json = _json.dumps(_leaders)

    _db_settings = db.session.get(LeagueSettings, 1) or LeagueSettings(id=1)
    from models import DUES_METHODS
    dues_active = Roster.query.filter_by(season_id=season_id, active=True).count()
    dues_paid = Roster.query.filter_by(season_id=season_id, active=True, dues_paid=True).count()
    return render_template('admin/season_detail.html',
                           season=season, teams=teams, roster=roster,
                           dues_active=dues_active, dues_paid=dues_paid,
                           dues_methods=DUES_METHODS, today=date.today().isoformat(),
                           roster_filter=roster_filter, team_filter=team_filter,
                           roster_map_json=roster_map_json, access_map=access_map,
                           sender_email=sender_email,
                           graph_configured=graph_configured,
                           avg_leaders_json=avg_leaders_json,
                           db_min_games=_db_settings.prizes_min_games if _db_settings.prizes_min_games is not None else 9,
                           db_top10=bool(_db_settings.prizes_top10),
                           email_draft=email_draft, page_path=page_path)


# The Send Email modal's choices, carried through the review page as hidden
# fields so Cancel there can reopen the modal as the editor left it.
_EMAIL_DRAFT_KEYS = ('recipient_mode', 'team_id', 'ha_min_games', 'ha_top10',
                     'bcc_recipients', 'attach_roster')


def _draft_bowler_ids(form):
    """Selected bowler ids from the modal (`bowler_ids`) or, on the review
    page, from the hidden field that carries them (`draft_bowler_ids`)."""
    if 'draft_bowler_ids' in form:
        return sorted(int(i) for i in form['draft_bowler_ids'].split(',')
                      if i.strip().isdigit())
    return sorted(form.getlist('bowler_ids', type=int))


def _email_draft_hidden_fields(form):
    fields = {k: form.get(k, '') for k in _EMAIL_DRAFT_KEYS}
    fields['draft_bowler_ids'] = ','.join(str(i) for i in _draft_bowler_ids(form))
    return fields


def _recipient_sig(form):
    """Identifies the modal's recipient choices. Addresses edited on the
    review page are reused only while these choices stay the same."""
    return '|'.join([form.get('recipient_mode', 'selected'), form.get('team_id', ''),
                     ','.join(str(i) for i in _draft_bowler_ids(form)),
                     form.get('ha_min_games', ''), form.get('ha_top10', ''),
                     form.get('bcc_recipients', '')])


def _email_draft(form, uploads, *, from_review):
    """What the Send Email modal reopens with.

    From the review page (Cancel): the subject, body and addresses as edited
    there, and the recipient choices as made in the modal. A banquet or
    payment list is already in that body, so those two options stay unset.
    From the modal itself (a draft `send_email` refused): the form as posted.
    Either way the files ride along in a fresh stash.
    """
    draft = {k: form.get(k, '') for k in _EMAIL_DRAFT_KEYS}
    draft.update(subject=form.get('subject', ''), body=form.get('body', ''),
                 bowler_ids=_draft_bowler_ids(form), **_stash_for_compose(uploads))
    if from_review:
        to_list, cc_list, bcc_list = _recipient_lists(form)
        draft.update(draft_to='\n'.join(to_list), draft_cc='\n'.join(cc_list),
                     draft_bcc='\n'.join(bcc_list), draft_sig=_recipient_sig(form))
    else:
        for k in ('draft_to', 'draft_cc', 'draft_bcc', 'draft_sig',
                  'include_banquet', 'include_payment_status'):
            draft[k] = form.get(k, '')
    return draft


def _draft_recipients(form):
    """(to, cc, bcc) as edited on an earlier review page, or None when there
    is no such draft or the recipient choices have changed since."""
    if not form.get('draft_sig') or form['draft_sig'] != _recipient_sig(form):
        return None
    return tuple([e.strip() for e in form.get(k, '').splitlines() if e.strip()]
                 for k in ('draft_to', 'draft_cc', 'draft_bcc'))


@admin_bp.route('/seasons/<int:season_id>/send-magic-links', methods=['POST'])
def send_magic_links(season_id):
    from routes.auth import send_otp_invite
    Season.query.get_or_404(season_id)
    bowler_ids = request.form.getlist('bowler_ids', type=int)
    if not bowler_ids:
        flash('No bowlers selected.', 'warning')
        return redirect(url_for('admin.season_detail', season_id=season_id))

    settings = db.session.get(LeagueSettings, 1)
    league_name = settings.league_name if settings else 'League Tracker'
    from models import _DEFAULT_INVITE_MESSAGE
    invite_body = (settings.invite_message if settings and settings.invite_message
                   else _DEFAULT_INVITE_MESSAGE)
    subject = f'{league_name}: invitation to the app'

    admin_bcc = current_app.config.get('GRAPH_SENDER_EMAIL', '') if len(bowler_ids) > 1 else ''

    sent = failed = no_email = 0
    for bid in bowler_ids:
        bowler = Bowler.query.get(bid)
        if not bowler:
            continue
        if not bowler.email:
            no_email += 1
            continue
        ok, _ = send_otp_invite(bowler, subject=subject, invite_body=invite_body,
                                bcc_admin=admin_bcc)
        if ok:
            sent += 1
        else:
            failed += 1

    parts = []
    if sent:
        parts.append(f'{sent} invite(s) sent')
    if no_email:
        parts.append(f'{no_email} skipped (no email on file)')
    if failed:
        parts.append(f'{failed} failed — check Graph API config')
    flash(', '.join(parts) + '.', 'success' if not failed else 'warning')
    return redirect(_safe_next(season_id))


@admin_bp.route('/seasons/<int:season_id>/send-email', methods=['POST'])
def send_email(season_id):
    season = Season.query.get_or_404(season_id)
    subject = request.form.get('subject', '').strip()
    body_text = request.form.get('body', '').strip()
    send_confirmed = request.form.get('send_confirmed') == '1'

    # The season page as the modal was opened on it, filters included.
    season_url = _safe_next(season_id)
    attach_roster = request.form.get('attach_roster') == '1'
    review_ctx = dict(
        cancel_url=season_url, cancel_to_compose=True,
        hidden_fields={**_email_draft_hidden_fields(request.form), 'next': _next_arg()},
        generated_attachments=[{
            'name': f'{season.name} Roster.pdf',
            'note': 'active bowlers by team, alphabetical, with emails',
            'url': url_for('admin.roster_report', season_id=season.id, format='pdf'),
        }] if attach_roster else [])

    if send_confirmed:
        def build_attachments():
            if not attach_roster:
                return []
            return [(f'{season.name} Roster.pdf', 'application/pdf',
                     _generate_roster_pdf(season_id))]
        return _send_reviewed_email(season, ok_url=season_url, review_ctx=review_ctx,
                                    build_attachments=build_attachments)

    # First POST — resolve recipients based on mode, then render review page.
    recipient_mode = request.form.get('recipient_mode', 'selected')

    # Attachments are held on disk until the confirmed send: files kept from
    # an earlier pass through the review page, plus new uploads.
    uploads = _carry_uploads(request.form, request.files)

    def back_to_modal(message, category='warning'):
        """Refuse the draft and reopen the modal holding it."""
        flash(message, category)
        return _season_page(season, _email_draft(request.form, uploads, from_review=False))

    if not subject or not body_text:
        return back_to_modal('Subject and body are required.')
    upload_bytes = sum(len(d) for _n, _c, d in uploads)
    if upload_bytes > ATTACH_MAX_TOTAL:
        return back_to_modal(f'Attachments total {_fmt_size(upload_bytes)}; the limit is '
                             f'{_fmt_size(ATTACH_MAX_TOTAL)} per email. Untick a file '
                             f'and try again.', 'danger')

    # Optionally append banquet attendance block to the body before review.
    if request.form.get('include_banquet') == '1':
        block = _banquet_block_text(season_id)
        if block:
            body_text = (body_text.rstrip() + '\n' + block).strip()
    ps_kind = request.form.get('include_payment_status', '')
    if ps_kind in PAYMENT_STATUS_KINDS:
        block = _payment_status_text(_payment_status_context(season_id, ps_kind))
        if block:
            body_text = (body_text.rstrip() + '\n' + block).strip()

    if recipient_mode == 'selected':
        bowler_ids = request.form.getlist('bowler_ids', type=int)
        bowlers = Bowler.query.filter(Bowler.id.in_(bowler_ids)).all() if bowler_ids else []
    elif recipient_mode == 'all_active':
        active_ids = [r.bowler_id for r in
                      Roster.query.filter_by(season_id=season_id, active=True).all()]
        bowlers = Bowler.query.filter(Bowler.id.in_(active_ids)).all()
    elif recipient_mode == 'team':
        team_id = request.form.get('team_id', type=int)
        if team_id:
            t_ids = [r.bowler_id for r in
                     Roster.query.filter_by(season_id=season_id, team_id=team_id, active=True).all()]
            bowlers = Bowler.query.filter(Bowler.id.in_(t_ids)).all()
        else:
            bowlers = []
    elif recipient_mode == 'high_avg':
        from calculations import get_bowler_stats, get_latest_entered_week
        min_games = int(request.form.get('ha_min_games', 9) or 9)
        top10     = request.form.get('ha_top10') == '1'
        latest_week = get_latest_entered_week(season_id)
        bowlers = []
        if latest_week:
            active_roster = (Roster.query
                             .filter_by(season_id=season_id, active=True)
                             .join(Bowler).all())
            leaders = []
            for r in active_roster:
                stats = get_bowler_stats(r.bowler_id, season_id, latest_week.week_num)
                if stats['cumulative_games'] >= min_games:
                    leaders.append((r.bowler, stats['running_avg'], stats['display_handicap']))
            leaders.sort(key=lambda x: (-x[1], x[0].last_name))
            if top10:
                top10_avgs = set(sorted({avg for _, avg, _ in leaders}, reverse=True)[:10])
                leaders = [(b, avg, hcp) for b, avg, hcp in leaders if avg in top10_avgs]
            bowlers = [b for b, _, _ in leaders]
    else:
        bowlers = []

    bcc_emails = [b.email for b in bowlers if b.email]
    no_email_bowlers = [b for b in bowlers if not b.email]

    # Default routing: TO = team captains, BCC = recipients.
    teams = Team.query.filter_by(season_id=season_id).order_by(Team.number).all()
    captain_info = _resolve_captain_emails(teams, season_id)
    to_emails = [e for _t, _b, e in captain_info if e]
    missing_captains = [t for t, _b, e in captain_info if not e]

    # Checkbox: BCC all recipients (default). When unchecked, recipients move
    # to the CC line so the group thread is visible; captains stay in TO.
    cc_emails = []
    if request.form.get('bcc_recipients') != '1':
        cc_emails = bcc_emails
        bcc_emails = []

    # Addresses edited on an earlier pass through the review page stand while
    # the recipient choices in the modal are unchanged.
    edited = _draft_recipients(request.form)
    if edited:
        to_emails, cc_emails, bcc_emails = edited

    if not (to_emails or cc_emails or bcc_emails):
        return back_to_modal('No recipients with email addresses found.')

    return _review_email(season, subject=subject, body_text=body_text,
                         to_emails=to_emails, cc_emails=cc_emails, bcc_emails=bcc_emails,
                         uploads=uploads,
                         missing_captains=missing_captains,
                         no_email_bowlers=no_email_bowlers, **review_ctx)


@admin_bp.route('/viewer-access', methods=['GET', 'POST'])
def viewer_access():
    if request.method == 'POST':
        enabled = set(request.form.getlist('enabled'))
        for perm in ViewerPermission.query.all():
            perm.viewer_accessible = perm.endpoint in enabled
        db.session.commit()
        flash('Viewer access updated.', 'success')
        return redirect(url_for('admin.viewer_access'))
    perms = ViewerPermission.query.order_by(ViewerPermission.label).all()
    return render_template('admin/viewer_access.html', perms=perms)


# ---------------------------------------------------------------------------
# Team editing
# ---------------------------------------------------------------------------

@admin_bp.route('/seasons/<int:season_id>/teams/<int:team_id>/edit', methods=['GET', 'POST'])
def edit_team(season_id, team_id):
    season = Season.query.get_or_404(season_id)
    team = Team.query.get_or_404(team_id)
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        if name:
            team.name = name
        team.captain_name = request.form.get('captain_name', '').strip() or None
        db.session.commit()
        flash(f'{team.name} updated.', 'success')
        return redirect(url_for('admin.season_detail', season_id=season_id))
    return render_template('admin/edit_team.html', season=season, team=team)


# ---------------------------------------------------------------------------
# Roster management
# ---------------------------------------------------------------------------

@admin_bp.route('/seasons/<int:season_id>/roster/add', methods=['GET', 'POST'])
def add_bowler(season_id):
    season = Season.query.get_or_404(season_id)
    teams = Team.query.filter_by(season_id=season_id).order_by(Team.number).all()
    # Bowlers not already on this season's roster
    existing_ids = [r.bowler_id for r in Roster.query.filter_by(season_id=season_id)]
    available = Bowler.query.filter(
        Bowler.id.notin_(existing_ids)
    ).order_by(Bowler.last_name).all() if existing_ids else Bowler.query.order_by(Bowler.last_name).all()

    if request.method == 'POST':
        action = request.form.get('action')

        if action == 'existing':
            bowler_id = int(request.form['bowler_id'])
        else:
            # Create new bowler
            bowler = Bowler(
                last_name=request.form['last_name'].strip(),
                first_name=request.form.get('first_name', '').strip() or None,
                nickname=request.form.get('nickname', '').strip() or None,
                email=request.form.get('email', '').strip() or None,
            )
            db.session.add(bowler)
            db.session.flush()
            bowler_id = bowler.id

        team_id = int(request.form['team_id'])
        prior_hcp = int(request.form.get('prior_handicap') or 0)
        joined_week = int(request.form.get('joined_week') or 1)

        roster_entry = Roster(
            bowler_id=bowler_id,
            season_id=season_id,
            team_id=team_id,
            active=True,
            prior_handicap=prior_hcp,
            joined_week=joined_week,
        )
        db.session.add(roster_entry)
        db.session.commit()
        flash('Bowler added to roster.', 'success')
        return redirect(_safe_next(season_id))

    preselect_id = request.args.get('bowler_id', type=int)
    return render_template('admin/add_bowler.html',
                           season=season, teams=teams, available=available,
                           preselect_id=preselect_id, next_url=_next_arg())


@admin_bp.route('/settings', methods=['GET', 'POST'])
def league_settings():
    settings = db.session.get(LeagueSettings, 1)
    if not settings:
        settings = LeagueSettings(id=1)
        db.session.add(settings)
        db.session.commit()
    active_season = Season.query.filter_by(is_active=True).order_by(Season.id.desc()).first()
    if request.method == 'POST':
        league_name = request.form.get('league_name', '').strip()
        if league_name:
            settings.league_name = league_name
        settings.use_nickname = (request.form.get('use_nickname') == 'on')
        settings.show_captain_name = (request.form.get('show_captain_name') == 'on')
        invite_msg = request.form.get('invite_message', '').strip()
        if invite_msg:
            settings.invite_message = invite_msg
        if active_season:
            try:
                active_season.handicap_base = int(request.form.get('handicap_base', active_season.handicap_base))
                active_season.blind_scratch = int(request.form.get('blind_scratch', active_season.blind_scratch))
                active_season.blind_handicap = int(request.form.get('blind_handicap', active_season.blind_handicap))
            except (ValueError, TypeError):
                pass
            arrival = request.form.get('arrival_time', '').strip()
            start = request.form.get('start_time', '').strip()
            if arrival:
                active_season.arrival_time = arrival
            if start:
                active_season.start_time = start
        db.session.commit()
        flash('League settings saved.', 'success')
        return redirect(url_for('admin.seasons'))
    from models import _DEFAULT_INVITE_MESSAGE
    return render_template('admin/league_settings.html', settings=settings,
                           active_season=active_season,
                           default_invite_message=_DEFAULT_INVITE_MESSAGE)


@admin_bp.route('/bowlers/<int:bowler_id>/edit', methods=['GET', 'POST'])
def edit_bowler(bowler_id):
    bowler = Bowler.query.get_or_404(bowler_id)
    season_id = request.args.get('season_id', type=int) or request.form.get('season_id', type=int)
    season = db.session.get(Season, season_id) if season_id else None
    roster = Roster.query.filter_by(bowler_id=bowler_id, season_id=season_id).first() if season_id else None
    teams = Team.query.filter_by(season_id=season_id).order_by(Team.number).all() if season_id else []

    if request.method == 'POST':
        last_name = request.form.get('last_name', '').strip()
        if last_name:
            bowler.last_name = last_name
        bowler.first_name = request.form.get('first_name', '').strip() or None
        bowler.nickname = request.form.get('nickname', '').strip() or None
        bowler.email = request.form.get('email', '').strip() or None
        bowler.career_notes = request.form.get('career_notes', '').strip() or None

        new_is_editor = 'is_editor' in request.form
        if bowler.is_editor and not new_is_editor:
            editor_count = Bowler.query.filter_by(is_editor=True).count()
            if editor_count <= 1:
                flash('Cannot remove editor status — at least one editor must always exist.', 'danger')
                back = {'season_id': season_id} if season_id else {}
                if _next_arg():
                    back['next'] = _next_arg()
                return redirect(url_for('admin.edit_bowler', bowler_id=bowler_id, **back))
        bowler.is_editor = new_is_editor

        db.session.commit()
        flash('Bowler updated.', 'success')
        if season_id:
            return redirect(_safe_next(season_id))
        return redirect(url_for('admin.seasons'))

    return render_template('admin/edit_bowler.html', bowler=bowler,
                           season=season, roster=roster, teams=teams,
                           next_url=_next_arg())


@admin_bp.route('/bowlers/<int:bowler_id>/test-login')
def test_viewer_login(bowler_id):
    """Create a magic link token and redirect straight to it — no email sent.
    Editor-only (enforced by before_request). Use in an incognito window to
    preview the app as a viewer without disturbing your own session."""
    from routes.auth import send_magic_link as _send
    import uuid
    from datetime import datetime, timedelta
    from models import MagicLinkToken

    bowler = Bowler.query.get_or_404(bowler_id)
    if bowler.is_editor:
        flash(f'{bowler.display_name} is an editor — their view is the same as yours. '
              'Pick a non-editor bowler to test viewer mode.', 'warning')
        return redirect(request.referrer or url_for('admin.seasons'))

    now = datetime.utcnow()
    # Invalidate prior unused tokens
    MagicLinkToken.query.filter_by(bowler_id=bowler.id, used_at=None).update({'used_at': now})
    token_str = str(uuid.uuid4())
    db.session.add(MagicLinkToken(
        token=token_str,
        bowler_id=bowler.id,
        expires_at=now + timedelta(hours=1),
        created_at=now,
    ))
    db.session.commit()

    flash(f'Copy this URL into an incognito window to log in as {bowler.display_name} '
          f'(viewer). The link expires in 1 hour.', 'info')
    # Redirect to the token URL so clicking it here logs the editor in as that bowler.
    # Better: show the URL so they can paste it into incognito instead.
    from flask import request as req, url_for as _url
    token_url = _url('auth.validate_token', token=token_str, _external=True)
    return render_template('admin/test_viewer_link.html',
                           bowler=bowler, token_url=token_url)


@admin_bp.route('/seasons/<int:season_id>/roster/<int:roster_id>/toggle', methods=['POST'])
def toggle_active(season_id, roster_id):
    r = Roster.query.get_or_404(roster_id)
    r.active = not r.active
    db.session.commit()
    return redirect(_safe_next(season_id))


# ---------------------------------------------------------------------------
# Season dues
# ---------------------------------------------------------------------------

def _dues_summary(season_id):
    """Active roster grouped by team with paid/unpaid splits.

    Feeds the payments report page and the dues email. `short_name(r)` gives
    last name only, or "F. Last" when two active bowlers share a last name.
    """
    season = Season.query.get_or_404(season_id)
    teams = Team.query.filter_by(season_id=season_id).order_by(Team.number).all()
    rows = (Roster.query.filter_by(season_id=season_id, active=True)
            .join(Bowler).order_by(Bowler.last_name, Bowler.first_name).all())
    last_counts = {}
    for r in rows:
        last_counts[r.bowler.last_name] = last_counts.get(r.bowler.last_name, 0) + 1

    def short_name(r):
        b = r.bowler
        if last_counts.get(b.last_name, 0) > 1 and b.first_name:
            return f'{b.first_name[:1]}. {b.last_name}'
        return b.last_name or b.first_name or '(unknown)'

    by_team = []
    for t in teams:
        t_rows = [r for r in rows if r.team_id == t.id]
        by_team.append({
            'team': t,
            'rows': t_rows,
            'paid': [r for r in t_rows if r.dues_paid],
            'unpaid': [r for r in t_rows if not r.dues_paid],
        })
    paid = [r for r in rows if r.dues_paid]
    unpaid = [r for r in rows if not r.dues_paid]
    method_counts = {}
    for r in paid:
        key = r.dues_method or 'unspecified'
        method_counts[key] = method_counts.get(key, 0) + 1
    return {
        'season': season, 'teams': teams, 'by_team': by_team,
        'rows': rows, 'paid': paid, 'unpaid': unpaid,
        'method_counts': method_counts, 'short_name': short_name,
    }


def _dues_block_text(summary):
    """Plain-text payment status block appended to the dues email body."""
    name = summary['short_name']
    lines = [
        '', '----',
        f"{summary['season'].name} season dues — payment status "
        f"(as of {date.today().strftime('%b %d, %Y')})",
        f"Paid: {len(summary['paid'])} of {len(summary['rows'])} active bowlers · "
        f"Unpaid: {len(summary['unpaid'])}",
        '',
    ]
    for g in summary['by_team']:
        t = g['team']
        label = t.name + (f' ({t.captain_name})' if t.captain_name else '')
        lines.append(f"{label}: {len(g['paid'])} of {len(g['rows'])} paid")
        lines.append('  Unpaid: ' + (', '.join(name(r) for r in g['unpaid']) or '(none — all paid)'))
        lines.append('  Paid: ' + (', '.join(name(r) for r in g['paid']) or '(none)'))
        lines.append('')
    return '\n'.join(lines).rstrip()


# ---------------------------------------------------------------------------
# Payment status list (team → name → paid, plus banquet RSVP)
# Feeds the mobile home box, the per-kind report page, and the email block.
# ---------------------------------------------------------------------------

PAYMENT_STATUS_KINDS = ('dues', 'banquet')


def _full_name(b):
    if b.first_name:
        return f'{b.last_name}, {b.first_name}'
    return b.last_name or '(unknown)'


def _payment_status_context(season_id, kind):
    """Active roster grouped by team with per-bowler paid status.

    kind='dues'    → Roster.dues_paid
    kind='banquet' → BanquetAttendee.paid + attending (rsvp), write-ins last
    Returns None when kind is unknown or the banquet is not configured.
    Rows: {'name', 'paid', 'rsvp'} (rsvp is 'yes'/'no'/'unknown', dues → None).
    """
    if kind not in PAYMENT_STATUS_KINDS:
        return None
    season = Season.query.get_or_404(season_id)
    teams = Team.query.filter_by(season_id=season_id).order_by(Team.number).all()
    rosters = (Roster.query.filter_by(season_id=season_id, active=True)
               .join(Bowler).order_by(Bowler.last_name, Bowler.first_name).all())

    writeins = []
    if kind == 'dues':
        label = f'{season.name} season dues'
        status_of = {r.bowler_id: (bool(r.dues_paid), None) for r in rosters}
    else:
        from routes.entry import _ensure_banquet_rows
        config = BanquetConfig.query.filter_by(season_id=season_id).first()
        banquet_week = Week.query.filter_by(season_id=season_id, tournament_type='banquet').first()
        if not banquet_week and not config:
            return None
        _ensure_banquet_rows(season_id)
        label = season.tournament_labels.get('banquet', 'End of Season Banquet')
        attendees = BanquetAttendee.query.filter_by(season_id=season_id).all()
        status_of = {a.bowler_id: (bool(a.paid), a.attending or 'unknown')
                     for a in attendees if a.bowler_id}
        writeins = [{'name': a.guest_name or '(unknown)', 'paid': bool(a.paid),
                     'rsvp': a.attending or 'unknown'}
                    for a in sorted((a for a in attendees if not a.bowler_id),
                                    key=lambda a: (a.guest_name or '').lower())]

    by_team = []
    for t in teams:
        rows = []
        for r in rosters:
            if r.team_id != t.id:
                continue
            paid, rsvp = status_of.get(r.bowler_id, (False, 'unknown' if kind == 'banquet' else None))
            rows.append({'name': _full_name(r.bowler), 'paid': paid, 'rsvp': rsvp})
        by_team.append({'team': t, 'rows': rows,
                        'paid_count': sum(1 for x in rows if x['paid'])})
    all_rows = [x for g in by_team for x in g['rows']] + writeins
    return {
        'season': season, 'kind': kind, 'label': label,
        'by_team': by_team, 'writeins': writeins,
        'total': len(all_rows),
        'paid_count': sum(1 for x in all_rows if x['paid']),
        'rsvp_yes': sum(1 for x in all_rows if x['rsvp'] == 'yes'),
        'rsvp_unknown': sum(1 for x in all_rows if x['rsvp'] == 'unknown'),
    }


def _payment_status_line(row):
    bits = []
    if row['rsvp'] is not None:
        bits.append({'yes': 'RSVP yes', 'no': 'RSVP no'}.get(row['rsvp'], 'no RSVP'))
    bits.append('paid' if row['paid'] else 'unpaid')
    return f"  {row['name']} — " + ', '.join(bits)


def _payment_status_text(ctx):
    """Plain-text block: team, then one line per bowler with status."""
    if not ctx:
        return ''
    lines = ['', '----',
             f"{ctx['label']} — payment status (as of {date.today().strftime('%b %d, %Y')})"]
    summary = f"Paid: {ctx['paid_count']} of {ctx['total']}"
    if ctx['kind'] == 'banquet':
        summary += f" · RSVP yes: {ctx['rsvp_yes']} · No response: {ctx['rsvp_unknown']}"
    lines += [summary, '']
    for g in ctx['by_team']:
        t = g['team']
        lines.append(t.name + (f' ({t.captain_name})' if t.captain_name else '')
                     + f" — {g['paid_count']} of {len(g['rows'])} paid")
        lines += [_payment_status_line(x) for x in g['rows']] or ['  (no active bowlers)']
        lines.append('')
    if ctx['writeins']:
        lines.append('Write-ins')
        lines += [_payment_status_line(x) for x in ctx['writeins']]
        lines.append('')
    return '\n'.join(lines).rstrip()


@admin_bp.route('/seasons/<int:season_id>/mobile-payment-display', methods=['POST'])
def mobile_payment_display(season_id):
    """Which payment-status boxes the mobile home page shows for this season."""
    season = Season.query.get_or_404(season_id)
    season.mobile_show_dues = request.form.get('mobile_show_dues') == '1'
    season.mobile_show_banquet = request.form.get('mobile_show_banquet') == '1'
    db.session.commit()
    flash('Mobile home page payment display updated.', 'success')
    return redirect(_safe_next(season_id))


@admin_bp.route('/seasons/<int:season_id>/payment-status/<kind>')
def payment_status_report(season_id, kind):
    ctx = _payment_status_context(season_id, kind)
    if ctx is None:
        flash('No banquet configured for this season.' if kind == 'banquet'
              else 'Unknown payment status report.', 'warning')
        return redirect(url_for('admin.season_detail', season_id=season_id))
    return render_template('admin/payment_status_report.html',
                           today_display=date.today().strftime('%B %d, %Y'), **ctx)


@admin_bp.route('/seasons/<int:season_id>/payment-status/<kind>/email', methods=['GET', 'POST'])
def payment_status_email(season_id, kind):
    """Payment status email: TO captains, BCC bowlers still owing, list in the body.

    Same two-step shape as `payment_email`: GET pre-fills the review page,
    POST with send_confirmed=1 sends what the editor left in the fields.
    """
    season = Season.query.get_or_404(season_id)
    report_url = url_for('admin.payment_status_report', season_id=season_id, kind=kind)

    ctx = _payment_status_context(season_id, kind)
    if ctx is None:
        flash('No banquet configured for this season.' if kind == 'banquet'
              else 'Unknown payment status report.', 'warning')
        return redirect(url_for('admin.season_detail', season_id=season_id))
    review_ctx = dict(
        action_url=url_for('admin.payment_status_email', season_id=season_id, kind=kind),
        cancel_url=report_url,
        page_title=f"{ctx['label']} — Payment Status Email",
        bcc_label='Bowlers still owing' if kind == 'dues' else 'Unpaid or no response')

    if request.method == 'POST' and request.form.get('send_confirmed') == '1':
        return _send_reviewed_email(season, ok_url=report_url, review_ctx=review_ctx,
                                    label='Payment status')

    settings = db.session.get(LeagueSettings, 1)
    league_name = settings.league_name if settings else 'League'
    subject = f"{league_name} — {ctx['label']}: payment status"
    if kind == 'banquet':
        intro = ('Captains,\n\n'
                 'Here is where we stand on banquet RSVPs and payments. If you have not '
                 'responded or paid yet, please let your captain or me know at the next '
                 'session. Reply to this email with any corrections.\n\nThanks!')
    else:
        intro = ('Captains,\n\n'
                 'Here is where we stand on season dues. If you are listed as unpaid, '
                 'please settle up with your captain or me at the next session. '
                 'Reply to this email with any corrections.\n\nThanks!')
    body_text = intro + '\n' + _payment_status_text(ctx)

    captain_info = _resolve_captain_emails([g['team'] for g in ctx['by_team']], season_id)
    to_emails = [e for _t, _b, e in captain_info if e]
    missing_captains = [t for t, _b, e in captain_info if not e]
    # BCC: bowlers still owing (dues) or not yet paid / no response (banquet).
    owing_ids = set()
    if kind == 'dues':
        owing_ids = {r.bowler_id for r in Roster.query.filter_by(season_id=season_id, active=True)
                     if not r.dues_paid}
    else:
        active_ids = {r.bowler_id for r in Roster.query.filter_by(season_id=season_id, active=True)}
        for a in BanquetAttendee.query.filter_by(season_id=season_id).all():
            if a.bowler_id in active_ids and (not a.paid) and a.attending != 'no':
                owing_ids.add(a.bowler_id)
    owing = (Bowler.query.filter(Bowler.id.in_(owing_ids)).order_by(Bowler.last_name).all()
             if owing_ids else [])
    bcc_emails = [b.email for b in owing if b.email]
    no_email_bowlers = [b for b in owing if not b.email]

    return _review_email(season, subject=subject, body_text=body_text,
                         to_emails=to_emails, bcc_emails=bcc_emails,
                         missing_captains=missing_captains,
                         no_email_bowlers=no_email_bowlers, **review_ctx)


# ---------------------------------------------------------------------------
# Email attachments (uploaded in the Send Email modal, held between the
# compose POST and the confirmed send POST)
# ---------------------------------------------------------------------------

ATTACH_MAX_TOTAL = 3 * 1024 * 1024   # Graph inline fileAttachment ceiling
_ATTACH_TOKEN_RE = __import__('re').compile(r'^[0-9a-f]{32}$')
DUPLICATE_SEND_MSG = ('That email was already sent (or the review page had expired), '
                      'so this submit was ignored. Compose it again if it never arrived.')
_ATTACH_STALE_SECS = 6 * 3600


def _attach_root():
    from config import get_db_path
    root = get_db_path().parent / 'tmp' / 'email-attachments'
    root.mkdir(parents=True, exist_ok=True)
    return root


def _purge_stale_attachments():
    import shutil, time
    cutoff = time.time() - _ATTACH_STALE_SECS
    for d in _attach_root().iterdir():
        try:
            if d.is_dir() and d.stat().st_mtime < cutoff:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass


def _clean_attachment_name(name):
    name = (name or '').replace('\\', '/').split('/')[-1]
    name = ''.join(ch for ch in name if ch.isprintable() and ch not in '"<>').strip()
    return name[:120] or 'attachment'


def _read_uploads(files):
    """(name, content_type, bytes) for each non-empty upload in `files`."""
    import mimetypes
    out = []
    for f in files or []:
        if not f or not f.filename:
            continue
        data = f.read()
        if not data:
            continue
        name = _clean_attachment_name(f.filename)
        ctype = f.mimetype or mimetypes.guess_type(name)[0] or 'application/octet-stream'
        out.append((name, ctype, data))
    return out


def _stash_attachments(items):
    """Write (name, ctype, bytes) items to a token dir; returns the token."""
    import json, uuid
    _purge_stale_attachments()
    token = uuid.uuid4().hex
    d = _attach_root() / token
    d.mkdir()
    manifest = []
    for i, (name, ctype, data) in enumerate(items):
        (d / f'{i}.bin').write_bytes(data)
        manifest.append({'name': name, 'ctype': ctype, 'size': len(data)})
    (d / 'manifest.json').write_text(json.dumps(manifest))
    return token


def _stashed_attachments(token, with_data=True, claimed=False):
    """Manifest entries for a token (plus bytes when with_data); [] if unknown."""
    import json
    if not token or not _ATTACH_TOKEN_RE.match(token):
        return []
    d = _attach_root() / (token + '-claimed' if claimed else token)
    mf = d / 'manifest.json'
    if not mf.exists():
        return []
    items = json.loads(mf.read_text())
    if with_data:
        for i, it in enumerate(items):
            it['data'] = (d / f'{i}.bin').read_bytes()
    return items


def _claim_attachments(token):
    """Take one-shot ownership of a stash and return its items.

    The stash dir is renamed atomically, so of two confirmed POSTs carrying
    the same token (a double-clicked Send Now) only the first gets the items;
    the second gets None and must not send. A missing or malformed token is
    not guarded (returns []) so older forms still send once.
    """
    if not token:
        return []
    if not _ATTACH_TOKEN_RE.match(token):
        return []
    d = _attach_root() / token
    try:
        d.rename(d.with_name(token + '-claimed'))
    except OSError:
        return None
    return _stashed_attachments(token, claimed=True)


def _discard_attachments(token):
    import shutil
    if token and _ATTACH_TOKEN_RE.match(token):
        for name in (token, token + '-claimed'):
            shutil.rmtree(_attach_root() / name, ignore_errors=True)


def _kept_attachments(items, form):
    """`items` less the files the editor unticked in a kept-attachments list."""
    if form.get('keep_attach_listed') != '1':
        return items
    keep = set(form.getlist('keep_attach'))
    return [it for i, it in enumerate(items) if str(i) in keep]


def _carry_uploads(form, files):
    """Every file the form holds, as (name, ctype, bytes): the stash under
    its `attach_token` (less any unticked) plus new uploads. The old stash
    is discarded; the caller stashes the result again for the next page."""
    token = form.get('attach_token', '')
    kept = _kept_attachments(_stashed_attachments(token), form)
    _discard_attachments(token)
    return ([(it['name'], it['ctype'], it['data']) for it in kept]
            + _read_uploads(files.getlist('attachments')))


def _attach_files(uploads):
    return [{'name': n, 'size': _fmt_size(len(d))} for n, _c, d in uploads]


def _stash_for_compose(uploads):
    """Hold `uploads` for a compose form: {'attach_token', 'attach_files'}."""
    uploads = list(uploads)
    return {'attach_token': _stash_attachments(uploads) if uploads else '',
            'attach_files': _attach_files(uploads)}


def _fmt_size(n):
    return f'{n / 1024:.0f} KB' if n < 1024 * 1024 else f'{n / 1024 / 1024:.1f} MB'


def _recipient_lists(form):
    """TO / CC / BCC lists from the review page (one address per line or comma)."""
    def addrs(key):
        raw = form.get(key, '').replace(',', '\n')
        return [e.strip() for e in raw.splitlines() if e.strip()]
    return addrs('to_emails'), addrs('cc_emails'), addrs('bcc_emails')


APP_URL = 'https://mlb.dglc.com'
EMAIL_FOOTER_TEXT = f"Don't forget to log into the app at {APP_URL}"


def _with_footer(html_body):
    """Append the app-login reminder that ends every league email."""
    footer = (f'<p style="margin-top:1.5em">Don&#39;t forget to log into the app at '
              f'<a href="{APP_URL}">{APP_URL}</a></p>')
    if '</body>' in html_body:
        return html_body.replace('</body>', footer + '\n</body>', 1)
    return html_body + footer


def _paragraph_html(body_text):
    import html as _html
    return '<p>' + _html.escape(body_text).replace('\n', '<br>') + '</p>'


def _review_email(season, *, subject, body_text, to_emails, bcc_emails,
                  cc_emails=(), uploads=(), **ctx):
    """Render the shared review page with a fresh one-shot send token.

    Every email flow renders through here so the review step (editable
    recipients and body, attachments, the token that makes Send Now
    one-shot) is the same everywhere. `uploads` are files the editor
    attached at compose time; they are stashed under the token until the
    confirmed POST. Extra keyword args pass straight to the template
    (`action_url`, `cancel_url`, `page_title`, `bcc_label`, `hidden_fields`,
    `generated_attachments`, `body_note`, `missing_captains`, ...).
    """
    uploads = list(uploads)
    ctx.setdefault('allow_attachments', True)
    return render_template('admin/email_review.html',
                           season=season, subject=subject, body_text=body_text,
                           to_emails=list(to_emails), cc_emails=list(cc_emails),
                           bcc_emails=list(bcc_emails),
                           attach_token=_stash_attachments(uploads),
                           attach_files=_attach_files(uploads),
                           **ctx)


def _send_reviewed_email(season, *, ok_url, review_ctx=None, label='Email',
                         html_body_fn=None, build_attachments=None):
    """The confirmed step shared by every review page.

    Reads what the editor left in the review form, claims the one-shot
    token (a duplicate submit flashes and does not send), builds the
    attachments, sends once through Graph, and redirects to `ok_url`.

    When anything stops the send (a missing field, an attachment that fails
    to build, files over the limit, a Graph error) the review page renders
    again holding the subject, body, recipients and files as submitted,
    under a fresh token. `review_ctx` is the template context the route
    gave `_review_email` the first time.

    `html_body_fn(body_text)` renders the body (default: escaped
    paragraphs). `build_attachments()` returns [(name, ctype, bytes)] for
    server-generated files; if it raises, nothing is sent. Files stashed at
    compose time and any added on the review page are merged in after it.
    """
    subject = request.form.get('subject', '').strip()
    body_text = request.form.get('body', '').strip()
    to_list, cc_list, bcc_list = _recipient_lists(request.form)

    token = request.form.get('attach_token', '')
    stashed = _claim_attachments(token)
    if stashed is None:
        flash(DUPLICATE_SEND_MSG, 'info')
        return redirect(ok_url)
    uploads = ([(it['name'], it['ctype'], it['data'])
                for it in _kept_attachments(stashed, request.form)]
               + _read_uploads(request.files.getlist('attachments')))
    _discard_attachments(token)

    def review_again(message, category='danger'):
        flash(message, category)
        return _review_email(season, subject=subject, body_text=body_text,
                             to_emails=to_list, cc_emails=cc_list, bcc_emails=bcc_list,
                             uploads=uploads, **(review_ctx or {}))

    if not subject or not body_text:
        return review_again('Subject and body are required.', 'warning')
    if not to_list and not bcc_list:
        return review_again('No recipients — set at least one TO or BCC address.', 'warning')

    try:
        attachments = list(build_attachments()) if build_attachments else []
    except Exception as exc:
        return review_again(f'Attachment failed — email not sent: {exc}')
    attachments += uploads
    total_bytes = sum(len(d) for _n, _c, d in attachments)
    if total_bytes > ATTACH_MAX_TOTAL:
        return review_again(f'Attachments total {_fmt_size(total_bytes)}; the limit is '
                            f'{_fmt_size(ATTACH_MAX_TOTAL)} per email. Email not sent. '
                            f'Untick a file below and send again.')

    html_body = _with_footer((html_body_fn or _paragraph_html)(body_text))
    try:
        _send_via_graph(current_app.config, subject, html_body,
                        to_list, bcc_list, cc_list=cc_list, attachments=attachments)
    except Exception as exc:
        return review_again(f'Email failed, nothing was sent: {exc}')
    total = len(to_list) + len(cc_list) + len(bcc_list)
    attached = (f' with {len(attachments)} attachment'
                f'{"s" if len(attachments) != 1 else ""}') if attachments else ''
    flash(f'{label} sent ({len(to_list)} TO, {len(cc_list)} CC, '
          f'{len(bcc_list)} BCC — {total} total){attached}.', 'success')
    return redirect(ok_url)


def _next_arg():
    """Same-site `next` path from the form or query string, else ''."""
    nxt = request.form.get('next') or request.args.get('next') or ''
    if nxt.startswith('/') and not nxt.startswith('//'):
        return nxt
    return ''


def _safe_next(season_id):
    """Redirect target after a roster action: the page the button was on,
    so an Active/All or team filter on the season page survives the edit."""
    return _next_arg() or url_for('admin.season_detail', season_id=season_id)


@admin_bp.route('/seasons/<int:season_id>/roster/<int:roster_id>/dues', methods=['POST'])
def mark_dues(season_id, roster_id):
    """Mark a roster row's season dues paid (with method/date/note) or unpaid."""
    from models import DUES_METHODS
    r = Roster.query.get_or_404(roster_id)
    if r.season_id != season_id:
        flash('Roster entry does not belong to this season.', 'danger')
        return redirect(url_for('admin.season_detail', season_id=season_id))

    if request.form.get('action') == 'unpay':
        r.dues_paid = False
        r.dues_method = None
        r.dues_date = None
        r.dues_note = None
        flash(f'{r.bowler.last_name} marked unpaid.', 'secondary')
    else:
        method = request.form.get('method', '')
        if method not in DUES_METHODS:
            flash('Pick a payment method.', 'warning')
            return redirect(_safe_next(season_id))
        raw_date = request.form.get('date', '').strip()
        try:
            paid_date = date.fromisoformat(raw_date) if raw_date else date.today()
        except ValueError:
            paid_date = date.today()
        r.dues_paid = True
        r.dues_method = method
        r.dues_date = paid_date
        r.dues_note = request.form.get('note', '').strip()[:128] or None
        flash(f'{r.bowler.last_name} marked paid ({method}).', 'success')
    db.session.commit()
    return redirect(_safe_next(season_id))


@admin_bp.route('/seasons/<int:season_id>/payments')
def payments_report(season_id):
    from models import DUES_METHODS
    summary = _dues_summary(season_id)
    return render_template('admin/payments_report.html',
                           dues_methods=DUES_METHODS,
                           today=date.today().isoformat(),
                           today_display=date.today().strftime('%B %d, %Y'),
                           **summary)


def _roster_report_context(season_id):
    """Active roster grouped by team, alphabetical within each team.

    Feeds the printable roster page and the roster PDF the email flow attaches.
    """
    season = Season.query.get_or_404(season_id)
    teams = Team.query.filter_by(season_id=season_id).order_by(Team.number).all()
    rows = (Roster.query.filter_by(season_id=season_id, active=True)
            .join(Bowler).order_by(Bowler.last_name, Bowler.first_name).all())
    by_team = [{'team': t, 'rows': [r for r in rows if r.team_id == t.id]} for t in teams]
    unassigned = [r for r in rows if r.team_id not in {t.id for t in teams}]
    settings = db.session.get(LeagueSettings, 1)
    return {
        'season': season, 'teams': teams, 'by_team': by_team,
        'unassigned': unassigned, 'rows': rows,
        'league_name': settings.league_name if settings else 'League',
        'today_display': date.today().strftime('%B %d, %Y'),
    }


def _generate_roster_pdf(season_id):
    """Render the roster-by-team page to PDF bytes via WeasyPrint."""
    from weasyprint import HTML
    html_str = render_template('admin/roster_report.html', **_roster_report_context(season_id))
    return HTML(string=html_str).write_pdf()


@admin_bp.route('/seasons/<int:season_id>/roster-report')
def roster_report(season_id):
    """Printable active roster by team; `?format=pdf` returns the attachment inline."""
    if request.args.get('format') == 'pdf':
        from flask import Response
        season = Season.query.get_or_404(season_id)
        return Response(_generate_roster_pdf(season_id), mimetype='application/pdf',
                        headers={'Content-Disposition':
                                 f'inline; filename="{season.name} Roster.pdf"'})
    return render_template('admin/roster_report.html', **_roster_report_context(season_id))


@admin_bp.route('/seasons/<int:season_id>/payments/email', methods=['GET', 'POST'])
def payment_email(season_id):
    """Dues email: TO captains, BCC unpaid bowlers, report block in the body.

    GET renders the review page pre-filled; POST with send_confirmed=1 sends
    whatever the editor left in the fields (same shape as `send_email`).
    """
    season = Season.query.get_or_404(season_id)

    report_url = url_for('admin.payments_report', season_id=season_id)
    review_ctx = dict(action_url=url_for('admin.payment_email', season_id=season_id),
                      cancel_url=report_url,
                      page_title='Payment Report Email',
                      bcc_label='Unpaid bowlers')

    if request.method == 'POST' and request.form.get('send_confirmed') == '1':
        return _send_reviewed_email(season, ok_url=report_url, review_ctx=review_ctx,
                                    label='Payment report')

    summary = _dues_summary(season_id)
    settings = db.session.get(LeagueSettings, 1)
    league_name = settings.league_name if settings else 'League'
    subject = f'{league_name} — {season.name} dues: payment status'
    intro = ('Captains,\n\n'
             'Here is where we stand on season dues. If you are listed as unpaid, '
             'please settle up with your captain or me at the next session. '
             'Reply to this email with any corrections.\n\nThanks!')
    body_text = intro + '\n' + _dues_block_text(summary)

    captain_info = _resolve_captain_emails(summary['teams'], season_id)
    to_emails = [e for _t, _b, e in captain_info if e]
    missing_captains = [t for t, _b, e in captain_info if not e]
    bcc_emails = [r.bowler.email for r in summary['unpaid'] if r.bowler.email]
    no_email_bowlers = [r.bowler for r in summary['unpaid'] if not r.bowler.email]

    return _review_email(season, subject=subject, body_text=body_text,
                         to_emails=to_emails, bcc_emails=bcc_emails,
                         missing_captains=missing_captains,
                         no_email_bowlers=no_email_bowlers, **review_ctx)


@admin_bp.route('/seasons/<int:season_id>/roster/<int:roster_id>/edit', methods=['GET', 'POST'])
def edit_roster(season_id, roster_id):
    r = Roster.query.get_or_404(roster_id)
    season = Season.query.get_or_404(season_id)
    teams = Team.query.filter_by(season_id=season_id).order_by(Team.number).all()

    if request.method == 'POST':
        r.team_id = int(request.form['team_id'])
        r.prior_handicap = int(request.form.get('prior_handicap') or 0)
        r.joined_week = int(request.form.get('joined_week') or 1)
        db.session.commit()
        flash('Roster entry updated.', 'success')
        return redirect(_safe_next(season_id))

    return render_template('admin/edit_roster.html', r=r, season=season, teams=teams,
                           next_url=_next_arg())


# ---------------------------------------------------------------------------
# Schedule management
# ---------------------------------------------------------------------------

@admin_bp.route('/seasons/<int:season_id>/schedule', methods=['GET', 'POST'])
def schedule(season_id):
    season = Season.query.get_or_404(season_id)
    teams = Team.query.filter_by(season_id=season_id).order_by(Team.number).all()
    weeks = Week.query.filter_by(season_id=season_id).order_by(Week.week_num).all()
    existing = ScheduleEntry.query.filter_by(season_id=season_id).all()

    # Build lookup: {(week_num, matchup_num): entry}
    sched_map = {(e.week_num, e.matchup_num): e for e in existing}

    # Highest matchup number that actually has data, per week
    week_matchup_counts = {}
    for (wn, mn), e in sched_map.items():
        if e.team1_id or e.team2_id or e.lane_pair:
            week_matchup_counts[wn] = max(week_matchup_counts.get(wn, 0), mn)

    return render_template('admin/schedule.html',
                           season=season, teams=teams,
                           weeks=weeks, sched_map=sched_map,
                           week_matchup_counts=week_matchup_counts)


_INDIV_TOURNAMENT_TYPES = {'indiv_scratch', 'indiv_hcp_1', 'indiv_hcp_2'}


@admin_bp.route('/seasons/<int:season_id>/schedule/save', methods=['POST'])
def save_schedule(season_id):
    """Save schedule entries from form. Expects fields like week_1_matchup_1_t1, etc."""
    season = Season.query.get_or_404(season_id)

    # Build week-type lookup so we can handle solo (individual tournament) weeks
    week_map = {w.week_num: w for w in Week.query.filter_by(season_id=season_id).all()}

    # Collect all fields per matchup first so we never add a partial entry to the
    # session before all fields are set.
    updates = {}
    for key, val in request.form.items():
        # Expected key format: week_{wn}_matchup_{mn}_{field}
        parts = key.split('_')
        if len(parts) < 5 or parts[0] != 'week' or parts[2] != 'matchup':
            continue
        try:
            wn = int(parts[1])
            mn = int(parts[3])
            field = parts[4]
        except (ValueError, IndexError):
            continue
        updates.setdefault((wn, mn), {})[field] = val

    for (wn, mn), fields in updates.items():
        t1 = int(fields['t1']) if fields.get('t1') else None
        t2 = int(fields['t2']) if fields.get('t2') else None
        lane = fields.get('lane', '').strip()

        week = week_map.get(wn)
        is_solo = week and week.tournament_type in _INDIV_TOURNAMENT_TYPES

        entry = ScheduleEntry.query.filter_by(
            season_id=season_id, week_num=wn, matchup_num=mn
        ).first()

        if not entry:
            if is_solo and lane:
                # Individual tournament: create lane-only entry (no teams)
                entry = ScheduleEntry(season_id=season_id, week_num=wn, matchup_num=mn)
                db.session.add(entry)
            elif t1 and t2:
                entry = ScheduleEntry(season_id=season_id, week_num=wn, matchup_num=mn)
                db.session.add(entry)
            else:
                continue

        if is_solo:
            if lane:
                entry.lane_pair = lane
            else:
                # Lane cleared on a solo entry — delete it
                db.session.delete(entry)
                continue
        else:
            # Always write all three fields so clearing "—" takes effect
            entry.team1_id = t1 or None
            entry.team2_id = t2 or None
            entry.lane_pair = lane or None
            if not t1 and not t2 and not lane:
                # Everything cleared — remove the entry entirely
                db.session.delete(entry)
                continue

    # Delete entries beyond the selected matchup count for non-individual weeks
    for key, val in request.form.items():
        parts = key.split('_')
        # key format: week_{wn}_matchup_count
        if len(parts) == 4 and parts[0] == 'week' and parts[2] == 'matchup' and parts[3] == 'count':
            try:
                wn, count = int(parts[1]), int(val)
            except ValueError:
                continue
            week = week_map.get(wn)
            if week and week.tournament_type not in _INDIV_TOURNAMENT_TYPES:
                (ScheduleEntry.query
                 .filter_by(season_id=season_id, week_num=wn)
                 .filter(ScheduleEntry.matchup_num > count)
                 .delete())

    db.session.commit()
    flash('Schedule saved.', 'success')
    return redirect(url_for('admin.schedule', season_id=season_id))


# ---------------------------------------------------------------------------
# Home message
# ---------------------------------------------------------------------------

@admin_bp.route('/seasons/<int:season_id>/home-message', methods=['POST'])
def save_home_message(season_id):
    """Save the optional home-page message (editor only)."""
    from flask_login import current_user
    if not current_user.is_authenticated or not current_user.is_editor:
        abort(403)
    season = Season.query.get_or_404(season_id)
    season.home_message = request.form.get('home_message', '').strip() or None
    db.session.commit()
    return redirect(url_for('index'))


# ---------------------------------------------------------------------------
# Week date editing
# ---------------------------------------------------------------------------

@admin_bp.route('/seasons/<int:season_id>/weeks', methods=['GET', 'POST'])
def edit_weeks(season_id):
    season = Season.query.get_or_404(season_id)
    weeks = Week.query.filter_by(season_id=season_id).order_by(Week.week_num).all()

    labels = season.tournament_labels
    TOURNAMENT_TYPES = [
        ('', '— Regular week —'),
        ('club_championship', labels['club_championship']),
        ('indiv_scratch',     labels['indiv_scratch']),
        ('indiv_hcp_1',       labels['indiv_hcp_1']),
        ('indiv_hcp_2',       labels['indiv_hcp_2']),
        ('banquet',           labels['banquet']),
    ]

    if request.method == 'POST':
        # Save tournament display names and venue
        season.name_club_championship = request.form.get('name_club_championship', '').strip() or season.name_club_championship
        season.name_indiv_scratch     = request.form.get('name_indiv_scratch', '').strip()     or season.name_indiv_scratch
        season.name_indiv_hcp_1       = request.form.get('name_indiv_hcp_1', '').strip()       or season.name_indiv_hcp_1
        season.name_indiv_hcp_2       = request.form.get('name_indiv_hcp_2', '').strip()       or season.name_indiv_hcp_2
        season.name_banquet           = request.form.get('name_banquet', '').strip()           or season.name_banquet
        season.desc_club_championship = request.form.get('desc_club_championship', '').strip()
        season.desc_indiv_scratch     = request.form.get('desc_indiv_scratch', '').strip()
        season.desc_indiv_hcp_1       = request.form.get('desc_indiv_hcp_1', '').strip()
        season.desc_indiv_hcp_2       = request.form.get('desc_indiv_hcp_2', '').strip()
        season.desc_banquet           = request.form.get('desc_banquet', '').strip()
        venue = request.form.get('venue', '').strip()
        if venue in ('mountain_lakes_club', 'boonton_lanes'):
            season.venue = venue

        for wk in weeks:
            date_str = request.form.get(f'date_{wk.week_num}')
            pos_night = request.form.get(f'pos_{wk.week_num}') == 'on'
            tournament_type = request.form.get(f'tournament_{wk.week_num}') or None
            if date_str:
                wk.date = date.fromisoformat(date_str)
            wk.is_position_night = pos_night
            wk.tournament_type = tournament_type
        db.session.commit()
        flash('Week dates saved.', 'success')
        return redirect(url_for('admin.season_detail', season_id=season_id))

    return render_template('admin/edit_weeks.html', season=season, weeks=weeks,
                           tournament_types=TOURNAMENT_TYPES)


# ---------------------------------------------------------------------------
# Banquet config
# ---------------------------------------------------------------------------

@admin_bp.route('/seasons/<int:season_id>/banquet-config', methods=['GET', 'POST'])
def banquet_config(season_id):
    from decimal import Decimal, InvalidOperation
    season = Season.query.get_or_404(season_id)
    config = BanquetConfig.query.filter_by(season_id=season_id).first()
    banquet_week = Week.query.filter_by(
        season_id=season_id, tournament_type='banquet'
    ).first()

    if request.method == 'POST':
        if not config:
            config = BanquetConfig(season_id=season_id)
            db.session.add(config)
        config.location = request.form.get('location', '').strip() or None
        config.start_time = request.form.get('start_time', '').strip() or None
        price_str = request.form.get('price', '').strip()
        if price_str:
            try:
                config.price = Decimal(price_str)
            except InvalidOperation:
                flash('Price must be a number.', 'warning')
                return redirect(url_for('admin.banquet_config', season_id=season_id))
        else:
            config.price = None
        config.notes = request.form.get('notes', '').strip() or None

        date_str = request.form.get('banquet_date', '').strip()
        if date_str and banquet_week:
            banquet_week.date = date.fromisoformat(date_str)

        db.session.commit()
        flash('Banquet config saved.', 'success')
        return redirect(url_for('admin.season_detail', season_id=season_id))

    return render_template('admin/banquet_config.html',
                           season=season, config=config,
                           banquet_week=banquet_week)


# ---------------------------------------------------------------------------
# Matchup assignment (historical data fix)
# ---------------------------------------------------------------------------

@admin_bp.route('/seasons/<int:season_id>/assign_matchups')
def assign_matchups_list(season_id):
    season = Season.query.get_or_404(season_id)
    weeks = (Week.query
             .filter_by(season_id=season_id, is_entered=True, is_cancelled=False)
             .order_by(Week.week_num)
             .all())
    return render_template('admin/assign_matchups_list.html', season=season, weeks=weeks)


@admin_bp.route('/seasons/<int:season_id>/assign_matchups/<int:week_num>',
                methods=['GET', 'POST'])
def assign_matchups(season_id, week_num):
    season = Season.query.get_or_404(season_id)
    week = Week.query.filter_by(season_id=season_id, week_num=week_num).first_or_404()

    schedules = (ScheduleEntry.query
                 .filter_by(season_id=season_id, week_num=week_num)
                 .order_by(ScheduleEntry.matchup_num)
                 .all())

    # Build pairings: matchups 1&2 → pairing A, matchups 3&4 → pairing B
    pairings = []
    for base in [1, 3]:
        s1 = next((s for s in schedules if s.matchup_num == base), None)
        s2 = next((s for s in schedules if s.matchup_num == base + 1), None)
        if s1:
            pairings.append({'mnum1': base, 'mnum2': base + 1,
                             'sched1': s1, 'sched2': s2,
                             'teams': [s1.team1, s1.team2]})

    if request.method == 'POST':
        for key, val in request.form.items():
            if key.startswith('entry_'):
                entry_id = int(key[6:])
                entry = db.session.get(MatchupEntry, entry_id)
                if entry:
                    entry.matchup_num = int(val)

        db.session.flush()

        # Remove old blinds, re-add to balance each matchup
        MatchupEntry.query.filter_by(
            season_id=season_id, week_num=week_num, is_blind=True
        ).delete()
        db.session.flush()

        for pairing in pairings:
            for mnum in [pairing['mnum1'], pairing['mnum2']]:
                sched = pairing['sched1'] if mnum == pairing['mnum1'] else pairing['sched2']
                if not sched:
                    continue
                for team, other_team, side in [
                    (sched.team1, sched.team2, 'A'),
                    (sched.team2, sched.team1, 'B'),
                ]:
                    c_self = MatchupEntry.query.filter_by(
                        season_id=season_id, week_num=week_num,
                        matchup_num=mnum, team_id=team.id, is_blind=False
                    ).count()
                    c_other = MatchupEntry.query.filter_by(
                        season_id=season_id, week_num=week_num,
                        matchup_num=mnum, team_id=other_team.id, is_blind=False
                    ).count()
                    for _ in range(max(0, c_other - c_self)):
                        db.session.add(MatchupEntry(
                            season_id=season_id, week_num=week_num,
                            matchup_num=mnum, team_id=team.id,
                            is_blind=True, lane_side=side,
                            game1=season.blind_scratch,
                            game2=season.blind_scratch,
                            game3=season.blind_scratch,
                        ))

        db.session.commit()
        flash(f'Week {week_num} assignments saved.', 'success')

        # Advance to next unentered week
        next_week = (Week.query
                     .filter_by(season_id=season_id, is_entered=True, is_cancelled=False)
                     .filter(Week.week_num > week_num)
                     .order_by(Week.week_num)
                     .first())
        if next_week:
            return redirect(url_for('admin.assign_matchups',
                                    season_id=season_id, week_num=next_week.week_num))
        return redirect(url_for('admin.assign_matchups_list', season_id=season_id))

    # GET — load non-blind entries per team for each pairing
    pairing_data = []
    for pairing in pairings:
        team_entries = {}
        for team in pairing['teams']:
            entries = (MatchupEntry.query
                       .filter_by(season_id=season_id, week_num=week_num,
                                  team_id=team.id, is_blind=False)
                       .filter(MatchupEntry.matchup_num != EXTRA_MATCHUP_NUM)
                       .join(Bowler, MatchupEntry.bowler_id == Bowler.id)
                       .order_by(Bowler.last_name)
                       .all())
            team_entries[team.id] = entries
        pairing_data.append({**pairing, 'team_entries': team_entries})

    return render_template('admin/assign_matchups.html',
                           season=season, week=week, pairing_data=pairing_data)


# ---------------------------------------------------------------------------
# XLS season import (web UI)
# ---------------------------------------------------------------------------

NON_BOWLER_SHEETS = {
    'Instructions', 'Parameters', '2025 Banquet', 'wkly alpha', 'YTD alpha',
    'wkly high average', 'High Games ', 'team scoring', 'dummy', 'blinds',
    'Payout Formula', 'indiv payout', 'final handicap',
}

SKIP_NAMES = {'6 games worksheet', 'weekly highs'}


@admin_bp.route('/import_season', methods=['GET', 'POST'])
def import_season():
    if request.method == 'POST':
        try:
            import openpyxl
        except ImportError:
            flash('openpyxl is not installed. Run: pip install openpyxl', 'danger')
            return redirect(url_for('admin.import_season'))

        f = request.files.get('xls_file')
        if not f or not f.filename:
            flash('No file selected.', 'danger')
            return redirect(url_for('admin.import_season'))

        season_name = request.form.get('season_name', '').strip()
        num_weeks   = int(request.form.get('num_weeks', 23))
        half_boundary = int(request.form.get('half_boundary_week', 11))
        start_date_str = request.form.get('start_date', '')

        if not season_name:
            flash('Season name is required.', 'danger')
            return redirect(url_for('admin.import_season'))

        if Season.query.filter_by(name=season_name).first():
            flash(f'Season "{season_name}" already exists.', 'danger')
            return redirect(url_for('admin.import_season'))

        try:
            wb = openpyxl.load_workbook(io.BytesIO(f.read()), data_only=True)
        except Exception as e:
            flash(f'Could not read spreadsheet: {e}', 'danger')
            return redirect(url_for('admin.import_season'))

        # Deactivate current active season
        Season.query.filter_by(is_active=True).update({'is_active': False})

        season = Season(
            name=season_name,
            num_weeks=num_weeks,
            half_boundary_week=half_boundary,
            is_active=True,
            bowling_format='single',
        )
        if start_date_str:
            season.start_date = date.fromisoformat(start_date_str)
        db.session.add(season)
        db.session.flush()

        # Create 4 teams
        teams = []
        for i in range(1, 5):
            tname = request.form.get(f'team{i}_name', '').strip() or f'Team {i}'
            t = Team(season_id=season.id, number=i, name=tname)
            db.session.add(t)
            teams.append(t)
        db.session.flush()
        team_map = {t.number: t for t in teams}

        # Create week records
        for wn in range(1, num_weeks + 1):
            wk = Week(
                season_id=season.id,
                week_num=wn,
                is_position_night=(wn in [half_boundary, num_weeks - 1]),
            )
            if season.start_date:
                wk.date = season.start_date + timedelta(weeks=wn - 1)
            db.session.add(wk)

        # Post-season tournament weeks
        _add_postseason_weeks(season, num_weeks)
        db.session.flush()

        # ── Import roster from 'wkly alpha' sheet ──────────────────────────
        if 'wkly alpha' not in wb.sheetnames:
            flash('Spreadsheet is missing the "wkly alpha" sheet.', 'danger')
            db.session.rollback()
            return redirect(url_for('admin.import_season'))

        ws_alpha = wb['wkly alpha']
        bowler_added = bowler_skipped = 0

        for row in ws_alpha.iter_rows(min_row=8, max_row=70, min_col=1, max_col=21, values_only=True):
            last_name = row[0]
            if not last_name or not isinstance(last_name, str):
                continue
            if last_name.strip().lower() in SKIP_NAMES:
                continue

            first_name = (row[1] or '').strip() or None
            nickname   = (row[2] or '').strip() or None
            team_num   = row[3]
            curr_hcp   = int(row[9]) if row[9] else 0
            active     = str(row[15] or '').strip().lower() == 'yes'
            email      = (row[19] or '').strip() or None

            if team_num not in team_map:
                bowler_skipped += 1
                continue

            bowler = Bowler.query.filter_by(last_name=last_name.strip()).first()
            if not bowler:
                bowler = Bowler(last_name=last_name.strip(), first_name=first_name,
                                nickname=nickname, email=email)
                db.session.add(bowler)
                db.session.flush()
            else:
                if not bowler.nickname and nickname:
                    bowler.nickname = nickname
                if not bowler.email and email:
                    bowler.email = email

            roster_entry = Roster.query.filter_by(
                bowler_id=bowler.id, season_id=season.id
            ).first()
            if not roster_entry:
                roster_entry = Roster(
                    bowler_id=bowler.id, season_id=season.id,
                    team_id=team_map[team_num].id, active=active,
                    prior_handicap=curr_hcp, joined_week=1,
                )
                db.session.add(roster_entry)
            else:
                roster_entry.team_id = team_map[team_num].id
                roster_entry.active = active
                roster_entry.prior_handicap = curr_hcp
            bowler_added += 1

        db.session.flush()

        # ── Import per-bowler scores from individual sheets ─────────────────
        # matchup_num: teams 1&2 → 2 (B-side), teams 3&4 → 4 (B-side)
        def bowler_matchup_num(team_num):
            return 2 if team_num in (1, 2) else 4

        # Build a roster lookup: last_name → (bowler, team_num)
        roster_lookup = {}
        for row in ws_alpha.iter_rows(min_row=8, max_row=70, min_col=1, max_col=5, values_only=True):
            ln = row[0]
            tn = row[3]
            if ln and isinstance(ln, str) and ln.strip().lower() not in SKIP_NAMES and tn in team_map:
                roster_lookup[ln.strip()] = tn

        entries_added = 0
        for sheet_name in wb.sheetnames:
            if sheet_name in NON_BOWLER_SHEETS:
                continue
            ws_b = wb[sheet_name]
            rows = list(ws_b.iter_rows(values_only=True))
            if len(rows) < 11:
                continue

            week_row  = rows[6]   # row index 6 = row 7
            game1_row = rows[8]
            game2_row = rows[9]
            game3_row = rows[10]

            team_num = roster_lookup.get(sheet_name)
            if team_num is None:
                continue

            team_obj = team_map[team_num]
            bowler = Bowler.query.filter_by(last_name=sheet_name).first()
            if not bowler:
                continue

            matchup_num = bowler_matchup_num(team_num)
            side = 'B'

            for col in range(2, len(week_row)):
                wn = week_row[col]
                if not isinstance(wn, (int, float)):
                    continue
                wn = int(wn)
                if wn < 1 or wn > num_weeks:
                    continue

                g1 = game1_row[col] if col < len(game1_row) else None
                g2 = game2_row[col] if col < len(game2_row) else None
                g3 = game3_row[col] if col < len(game3_row) else None

                if g1 is None and g2 is None and g3 is None:
                    continue
                if g1 == 0 and g2 == 0 and g3 == 0:
                    continue

                entry = MatchupEntry(
                    season_id=season.id, week_num=wn,
                    matchup_num=matchup_num, team_id=team_obj.id,
                    bowler_id=bowler.id, is_blind=False, lane_side=side,
                    game1=int(g1) if g1 is not None else None,
                    game2=int(g2) if g2 is not None else None,
                    game3=int(g3) if g3 is not None else None,
                )
                db.session.add(entry)
                entries_added += 1

        # ── Import team points from 'team scoring' sheet ────────────────────
        from models import TeamPoints
        points_added = 0
        if 'team scoring' in wb.sheetnames:
            ws_ts = wb['team scoring']
            ts_rows = list(ws_ts.iter_rows(values_only=True))
            week_nums_entered = set()
            for row in ts_rows[7:]:
                if row[0] is None or not isinstance(row[0], (int, float)):
                    continue
                wn = int(row[0])
                if wn < 1 or wn > num_weeks:
                    continue
                # cols: T1A=2, T1B=3, T1tot=4, T2A=5, T2B=6, T2tot=7,
                #       T3A=8, T3B=9, T3tot=10, T4A=11, T4B=12, T4tot=13
                for ti, base_col in enumerate([2, 5, 8, 11], start=1):
                    if ti not in team_map:
                        continue
                    pts_a = row[base_col] or 0
                    pts_b = row[base_col + 1] or 0
                    mnum_a = 1 if ti in (1, 2) else 3
                    mnum_b = 2 if ti in (1, 2) else 4
                    team_id = team_map[ti].id
                    for mnum, pts in [(mnum_a, pts_a), (mnum_b, pts_b)]:
                        if pts > 0:
                            db.session.add(TeamPoints(
                                season_id=season.id, week_num=wn,
                                matchup_num=mnum, team_id=team_id,
                                points_earned=float(pts),
                            ))
                            points_added += 1
                week_nums_entered.add(wn)

            # Mark entered weeks
            for wn in week_nums_entered:
                wk = Week.query.filter_by(season_id=season.id, week_num=wn).first()
                if wk:
                    wk.is_entered = True

        db.session.commit()
        flash(
            f'Season "{season_name}" imported: {bowler_added} bowlers, '
            f'{entries_added} score entries, {points_added} team-point records.',
            'success'
        )
        return redirect(url_for('admin.season_detail', season_id=season.id))

    return render_template('admin/import_season.html')


# ---------------------------------------------------------------------------
# Mailing list management
# ---------------------------------------------------------------------------

@admin_bp.route('/seasons/<int:season_id>/mailing-list')
def mailing_list(season_id):
    season = Season.query.get_or_404(season_id)
    teams = Team.query.filter_by(season_id=season_id).order_by(Team.number).all()
    roster = (Roster.query
              .filter_by(season_id=season_id, active=True)
              .join(Bowler)
              .order_by(Bowler.last_name)
              .all())
    missing_email = [r for r in roster if not r.bowler.email]
    return render_template('admin/mailing_list.html',
                           season=season, teams=teams,
                           roster=roster, missing_email=missing_email)


# ---------------------------------------------------------------------------
# Weekly email compose and send
# ---------------------------------------------------------------------------

def _resolve_captain_emails(teams, season_id):
    """Return list of (team, bowler_or_None, email_or_None) for all teams."""
    result = []
    for team in teams:
        if not team.captain_name:
            result.append((team, None, None))
            continue
        # Try to match captain_name against bowler last_name in this season's roster
        roster_entry = (Roster.query
                        .filter_by(season_id=season_id)
                        .join(Bowler)
                        .filter(Bowler.last_name == team.captain_name)
                        .first())
        if roster_entry and roster_entry.bowler.email:
            result.append((team, roster_entry.bowler, roster_entry.bowler.email))
        else:
            result.append((team, None, None))
    return result


def _get_above_average_bowlers(season_id, week_num, threshold=30):
    """Return bowlers who bowled >= threshold pins above their prior running average."""
    from calculations import get_bowler_stats, merge_week_entries
    entries = merge_week_entries(MatchupEntry.query
               .filter_by(season_id=season_id, week_num=week_num, is_blind=False)
               .filter(MatchupEntry.bowler_id.isnot(None))
               .all())
    results = []
    seen = set()
    for entry in entries:
        if entry.bowler_id in seen:
            continue
        seen.add(entry.bowler_id)
        if entry.game_count == 0:
            continue
        prior = get_bowler_stats(entry.bowler_id, season_id, week_num - 1)
        prior_avg = prior.get('running_avg') or 0
        if prior_avg == 0:
            continue
        # No handicap yet: a new bowler with no prior-year handicap and
        # fewer than 6 games, whose average is still forming.
        if not prior.get('prior_handicap') and prior.get('cumulative_games', 0) < 6:
            continue
        games = entry.games_night1  # standard 3-game series only
        best_game = max(games) if games else 0
        diff = best_game - prior_avg
        if diff >= threshold:
            results.append({
                'bowler': entry.bowler,
                'team': entry.team,
                'games': games,
                'handicap': prior.get('display_handicap', 0),
                'best_game': best_game,
                'prior_avg': prior_avg,
                'diff': diff,
            })
    return sorted(results, key=lambda r: r['bowler'].last_name)


@admin_bp.route('/seasons/<int:season_id>/week/<int:week_num>/email', methods=['GET', 'POST'])
def email_compose(season_id, week_num):
    import json as _json
    from calculations import get_weekly_prizes, get_team_standings, get_bowler_stats
    from flask import current_app

    season = Season.query.get_or_404(season_id)
    week = Week.query.filter_by(season_id=season_id, week_num=week_num).first_or_404()
    teams = Team.query.filter_by(season_id=season_id).order_by(Team.number).all()
    settings = db.session.get(LeagueSettings, 1)
    league_name = (settings.league_name if settings else 'MLC Pirate Bowling League')

    captain_info = _resolve_captain_emails(teams, season_id)
    to_captains = [(t, b, e) for t, b, e in captain_info if e]
    missing_captains = [(t, b, e) for t, b, e in captain_info if not e]

    # BCC: active roster
    all_roster = (Roster.query
                  .filter_by(season_id=season_id, active=True)
                  .join(Bowler)
                  .order_by(Bowler.last_name)
                  .all())

    # Avg leaders for High Averages BCC option (sorted by avg desc, then last name)
    avg_leaders = []
    for r in all_roster:
        stats = get_bowler_stats(r.bowler_id, season_id, week_num)
        if stats['cumulative_games'] == 0:
            continue
        avg_leaders.append({
            'bowler_id': r.bowler.id,
            'last_name':  r.bowler.last_name,
            'email':      r.bowler.email or '',
            'games':      stats['cumulative_games'],
            'average':    stats['running_avg'],
            'handicap':   stats['display_handicap'],
        })
    avg_leaders.sort(key=lambda x: (-x['average'], x['last_name']))
    avg_leaders_json = _json.dumps(avg_leaders)

    prizes = get_weekly_prizes(season_id, week_num)
    above_avg = _get_above_average_bowlers(season_id, week_num)
    standings = get_team_standings(season_id, through_week=week_num)

    week_date_str = week.date.strftime('%B %d, %Y') if week.date else f'Week {week_num}'
    default_subject = f'{league_name} Standings -- Week {week_num}'

    # Read persisted filter settings from DB
    db_settings = db.session.get(LeagueSettings, 1) or LeagueSettings(id=1)
    db_min_games = db_settings.prizes_min_games if db_settings.prizes_min_games is not None else 9
    db_top10 = bool(db_settings.prizes_top10)

    compose_url = url_for('admin.email_compose', season_id=season_id, week_num=week_num)
    week_url = url_for('entry.week_entry', season_id=season_id, week_num=week_num)

    # What the compose form shows: defaults on a fresh visit, or what the
    # editor had on the review page when they press Cancel there.
    form_vals = {
        'subject': default_subject,
        'to_emails': ', '.join(e for _t, _b, e in to_captains),
        'cc_emails': '',
        'bcc_scope': 'all',
        'body_text': _weekly_auto_text(above_avg, prizes, standings, week_num,
                                       _week_team_points(season_id, week_num)),
        'include_banquet': False,
        'attach_pdf': True,
        'attach_token': '', 'attach_files': [],
        'draft_bcc': '', 'draft_sig': '',
    }

    def bcc_sig():
        """Identifies the BCC choice; a BCC list edited on the review page
        is reused only while it stays the same."""
        f = request.form
        return '|'.join([f.get('bcc_scope', 'all'), str(f.get('pdf_min_games', '')),
                         '1' if f.get('pdf_top10') == '1' else '0'])

    if request.method == 'POST' and request.form.get('back_to_compose') == '1':
        to_list, cc_list, bcc_edited = _recipient_lists(request.form)
        form_vals.update(_stash_for_compose(_carry_uploads(request.form, request.files)))
        form_vals.update({
            'draft_bcc': '\n'.join(bcc_edited), 'draft_sig': bcc_sig(),
            'subject': request.form.get('subject', default_subject),
            'to_emails': ', '.join(to_list),
            'cc_emails': ', '.join(cc_list),
            'bcc_scope': request.form.get('bcc_scope', 'all'),
            'body_text': request.form.get('body', ''),
            'include_banquet': request.form.get('include_banquet') == '1',
            'attach_pdf': request.form.get('attach_pdf') == '1',
        })
    elif request.method == 'POST':
        send_confirmed = request.form.get('send_confirmed') == '1'
        test_only = request.form.get('test_only') == '1'
        attach_pdf = request.form.get('attach_pdf') == '1'
        include_banquet = request.form.get('include_banquet') == '1'

        # PDF filter settings — always save to DB for persistence
        from sqlalchemy import text as _text
        pdf_min_games = int(request.form.get('pdf_min_games', db_min_games) or db_min_games)
        pdf_top10 = request.form.get('pdf_top10') == '1'
        db.session.execute(_text(
            'UPDATE league_settings SET prizes_min_games=:mg, prizes_top10=:t10 WHERE id=1'
        ), {'mg': pdf_min_games, 't10': 1 if pdf_top10 else 0})
        db.session.commit()
        db_min_games = pdf_min_games
        db_top10 = pdf_top10

        def build_html(body_text):
            html_body = _build_email_html(body_text)
            if include_banquet:
                html_body += _banquet_block_html(season_id)
            return html_body

        def build_attachments():
            if not attach_pdf:
                return []
            try:
                pdf_bytes = _generate_prizes_pdf(season_id, week_num,
                                                 min_games=pdf_min_games, top10=pdf_top10)
            except Exception as pdf_err:
                flash(f'PDF generation failed (email sent without attachment): {pdf_err}', 'warning')
                return []
            return [(f'Week{week_num}_Standings.pdf', 'application/pdf', pdf_bytes)]

        review_ctx = dict(
            missing_captains=[t for t, _b, _e in missing_captains],
            action_url=compose_url, cancel_url=compose_url,
            page_title=f'Review Weekly Email — Week {week_num}',
            bcc_label='Players',
            cancel_to_compose=True, body_rows=20,
            hidden_fields={'bcc_scope': request.form.get('bcc_scope', 'all'),
                           'attach_pdf': '1' if attach_pdf else '0',
                           'include_banquet': '1' if include_banquet else '0',
                           'pdf_min_games': pdf_min_games,
                           'pdf_top10': '1' if pdf_top10 else '0'},
            generated_attachments=[{
                'name': f'Week{week_num}_Standings.pdf',
                'note': 'prizes and standings through this week',
            }] if attach_pdf else [])

        if send_confirmed:
            return _send_reviewed_email(season, ok_url=week_url, review_ctx=review_ctx,
                                        label='Weekly email', html_body_fn=build_html,
                                        build_attachments=build_attachments)

        subject = request.form.get('subject', default_subject).strip()
        body_text = request.form.get('body_text', '').strip()
        bcc_scope = request.form.get('bcc_scope', 'all')
        to_list = [e.strip() for e in request.form.get('to_emails', '').split(',') if e.strip()]
        cc_list = [e.strip() for e in request.form.get('cc_emails', '').split(',') if e.strip()]
        # A failed test send re-renders the compose page with what was typed.
        form_vals.update({'subject': subject, 'to_emails': ', '.join(to_list),
                          'cc_emails': ', '.join(cc_list), 'bcc_scope': bcc_scope,
                          'body_text': body_text, 'include_banquet': include_banquet,
                          'attach_pdf': attach_pdf,
                          'attach_token': request.form.get('attach_token', ''),
                          'attach_files': [
                              {'name': it['name'], 'size': _fmt_size(it['size'])}
                              for it in _stashed_attachments(
                                  request.form.get('attach_token', ''), with_data=False)],
                          'draft_bcc': request.form.get('draft_bcc', ''),
                          'draft_sig': request.form.get('draft_sig', '')})

        if test_only:
            sender = current_app.config.get('GRAPH_SENDER_EMAIL', '')
            try:
                _send_via_graph(current_app.config, f'[TEST] {subject}',
                                _with_footer(build_html(body_text)),
                                [sender] if sender else [], [], cc_list=[],
                                attachments=build_attachments())
                flash(f'Test email sent to {sender or "you"}.', 'success')
                return redirect(week_url)
            except Exception as e:
                flash(f'Email send failed: {e}', 'danger')
        else:
            # Build BCC list
            if bcc_scope == 'all':
                bcc_list = list({r.bowler.email for r in all_roster if r.bowler.email})
            elif bcc_scope == 'high_avg':
                filtered = [l for l in avg_leaders if l['games'] >= pdf_min_games]
                if pdf_top10:
                    top10_avgs = set(sorted({l['average'] for l in filtered}, reverse=True)[:10])
                    filtered = [l for l in filtered if l['average'] in top10_avgs]
                bcc_list = list({l['email'] for l in filtered if l['email']})
            else:
                try:
                    team_num = int(bcc_scope)
                    bcc_list = list({r.bowler.email for r in all_roster
                                     if r.team.number == team_num and r.bowler.email})
                except ValueError:
                    bcc_list = list({r.bowler.email for r in all_roster if r.bowler.email})
            thomson = Bowler.query.filter(
                Bowler.last_name.ilike('Thomson'),
                Bowler.first_name.ilike('Mark')
            ).first()
            if thomson and thomson.email and thomson.email not in bcc_list:
                bcc_list.append(thomson.email)

            # A BCC list edited on an earlier pass through the review page
            # stands while the BCC choice is unchanged.
            if request.form.get('draft_sig') and request.form['draft_sig'] == bcc_sig():
                bcc_list = [e.strip() for e in request.form.get('draft_bcc', '').splitlines()
                            if e.strip()]

            return _review_email(
                season, subject=subject, body_text=body_text,
                to_emails=to_list, cc_emails=cc_list, bcc_emails=bcc_list,
                uploads=_carry_uploads(request.form, request.files), **review_ctx)

    graph_configured = bool(current_app.config.get('GRAPH_CLIENT_ID'))
    return render_template('admin/email_compose.html',
                           season=season, week=week, week_num=week_num,
                           teams=teams, settings=settings,
                           to_captains=to_captains,
                           missing_captains=missing_captains,
                           all_roster=all_roster,
                           avg_leaders_json=avg_leaders_json,
                           prizes=prizes,
                           above_avg=above_avg,
                           standings=standings,
                           default_subject=default_subject,
                           league_name=league_name,
                           mail_configured=graph_configured,
                           db_min_games=db_min_games,
                           db_top10=db_top10,
                           form_vals=form_vals)

# Module-level MSAL app cache — reuse the same ConfidentialClientApplication
# instance across calls so its internal token cache is preserved. This avoids
# a separate OAuth round-trip for every email when sending bulk invites.
_msal_app_cache: dict = {}


def _get_msal_app(tenant_id, client_id, client_secret):
    import msal
    if client_id not in _msal_app_cache:
        authority = f'https://login.microsoftonline.com/{tenant_id}'
        _msal_app_cache[client_id] = msal.ConfidentialClientApplication(
            client_id, authority=authority, client_credential=client_secret)
    return _msal_app_cache[client_id]


def _send_via_graph(app_config, subject, html_body, to_list, bcc_list,
                    cc_list=None,
                    pdf_attachment=None, pdf_filename=None,
                    attachments=None):
    """Send email via Microsoft Graph API using client-credentials OAuth2.

    `attachments` is a list of (filename, content_type, bytes). The older
    `pdf_attachment`/`pdf_filename` pair is kept for the weekly-standings
    path and is folded into the same list. Graph accepts inline
    fileAttachment bodies up to ~3 MB per message (see ATTACH_MAX_TOTAL).
    """
    import base64
    import json
    import urllib.request
    import urllib.parse

    tenant_id    = app_config['GRAPH_TENANT_ID']
    client_id    = app_config['GRAPH_CLIENT_ID']
    client_secret= app_config['GRAPH_CLIENT_SECRET']
    sender_email = app_config['GRAPH_SENDER_EMAIL']

    if not all([tenant_id, client_id, client_secret, sender_email]):
        raise RuntimeError('Microsoft Graph credentials not configured. '
                           'Set GRAPH_TENANT_ID, GRAPH_CLIENT_ID, '
                           'GRAPH_CLIENT_SECRET, GRAPH_SENDER_EMAIL in .env')

    # Acquire access token — reuses cached app instance and token within the
    # same worker process, so bulk sends only hit Microsoft's token endpoint once.
    app = _get_msal_app(tenant_id, client_id, client_secret)
    result = app.acquire_token_for_client(
        scopes=['https://graph.microsoft.com/.default'])

    if 'access_token' not in result:
        raise RuntimeError(f"Token acquisition failed: {result.get('error_description', result)}")

    token = result['access_token']

    # Build message payload
    to_recipients  = [{'emailAddress': {'address': e}} for e in to_list]
    cc_recipients  = [{'emailAddress': {'address': e}} for e in (cc_list or [])]
    bcc_recipients = [{'emailAddress': {'address': e}} for e in bcc_list]

    message = {
        'subject': subject,
        'body': {'contentType': 'HTML', 'content': html_body},
        'toRecipients': to_recipients,
        'ccRecipients': cc_recipients,
        'bccRecipients': bcc_recipients,
    }

    all_attachments = list(attachments or [])
    if pdf_attachment and pdf_filename:
        all_attachments.insert(0, (pdf_filename, 'application/pdf', pdf_attachment))
    if all_attachments:
        message['attachments'] = [{
            '@odata.type': '#microsoft.graph.fileAttachment',
            'name': name,
            'contentType': ctype or 'application/octet-stream',
            'contentBytes': base64.b64encode(data).decode('utf-8'),
        } for name, ctype, data in all_attachments]

    payload = json.dumps({'message': message, 'saveToSentItems': True}).encode('utf-8')

    url = f'https://graph.microsoft.com/v1.0/users/{sender_email}/sendMail'
    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            'Authorization': f'Bearer {token}',
            'Content-Type': 'application/json',
        },
        method='POST',
    )

    try:
        with urllib.request.urlopen(req) as resp:
            if resp.status not in (200, 202):
                raise RuntimeError(f'Graph API returned {resp.status}')
    except urllib.error.HTTPError as e:
        body = e.read().decode('utf-8', errors='replace')
        raise RuntimeError(f'Graph API error {e.code}: {body}')


def _banquet_summary(season_id):
    """Return dict with banquet config + grouped attendee lists, or None.

    Calls `_ensure_banquet_rows` first so every active rostered bowler has a
    row — then the grouping is a simple iteration over `banquet_attendees`.
    Within each status group, attendees are sorted by (team number, last name)
    so the email captains can scan their team quickly.
    """
    from routes.entry import _ensure_banquet_rows
    from models import Roster, Team
    season = Season.query.get(season_id)
    if not season:
        return None
    config = BanquetConfig.query.filter_by(season_id=season_id).first()
    banquet_week = Week.query.filter_by(
        season_id=season_id, tournament_type='banquet'
    ).first()
    if not banquet_week and not config:
        return None

    _ensure_banquet_rows(season_id)
    teams = (Team.query.filter_by(season_id=season_id)
             .order_by(Team.number).all())
    # team_by_bowler covers all rostered bowlers (active or not) so attendees
    # who've been deactivated still group with their team in the email block.
    rosters = (Roster.query.filter_by(season_id=season_id)
               .join(Team).all())
    team_by_bowler = {r.bowler_id: r.team for r in rosters}

    attendees = BanquetAttendee.query.filter_by(season_id=season_id).all()
    groups = {'yes_paid': [], 'yes_unpaid': [], 'no': [], 'unknown': []}
    for a in attendees:
        key = ('yes_paid' if a.attending == 'yes' and a.paid
               else 'yes_unpaid' if a.attending == 'yes'
               else 'no' if a.attending == 'no'
               else 'unknown')
        groups[key].append(a)

    def sort_key(a):
        team = team_by_bowler.get(a.bowler_id) if a.bowler_id else None
        team_num = team.number if team else 999  # write-ins last
        if a.bowler:
            return (team_num,
                    (a.bowler.last_name or '').lower(),
                    (a.bowler.first_name or '').lower())
        return (team_num, (a.guest_name or '').lower(), '')

    for k in groups:
        groups[k].sort(key=sort_key)

    return {
        'season': season,
        'config': config,
        'week': banquet_week,
        'groups': groups,
        'teams': teams,
        'team_by_bowler': team_by_bowler,
        'label': season.tournament_labels.get('banquet', 'End of Season Banquet'),
    }


def _banquet_team_segments(items, name_for, team_by_bowler, teams):
    """Subdivide a status group's attendees by team for the email block.

    Returns list of (label, [name, ...]) ordered by team.number, with a final
    'Write-ins' bucket for non-rostered guests. Empty teams are skipped.
    """
    by_team = {}
    writein_names = []
    for a in items:
        if a.bowler_id and a.bowler_id in team_by_bowler:
            tnum = team_by_bowler[a.bowler_id].number
            by_team.setdefault(tnum, []).append(name_for[a.id])
        else:
            writein_names.append(name_for[a.id])
    segments = []
    for t in teams:
        if t.number in by_team:
            segments.append((f'Team {t.number}', by_team[t.number]))
    if writein_names:
        segments.append(('Write-ins', writein_names))
    return segments


def _email_name_map(groups):
    """Build {attendee.id: display_name} for the email block.

    Rostered bowlers: last name only, or "F. Last" if the last name collides
    with another rostered attendee. Write-ins: guest_name as typed.
    """
    last_counts = {}
    all_attendees = [a for items in groups.values() for a in items]
    for a in all_attendees:
        if a.bowler and a.bowler.last_name:
            last_counts[a.bowler.last_name] = last_counts.get(a.bowler.last_name, 0) + 1
    name_for = {}
    for a in all_attendees:
        if a.bowler:
            last = a.bowler.last_name or ''
            if last_counts.get(last, 0) > 1 and a.bowler.first_name:
                name_for[a.id] = f'{a.bowler.first_name[:1]}. {last}'
            else:
                name_for[a.id] = last or (a.bowler.first_name or '(unknown)')
        else:
            name_for[a.id] = a.guest_name or '(unknown)'
    return name_for


def _banquet_block_html(season_id):
    """HTML block summarizing banquet attendance for email body. Empty string if not configured."""
    import html as h
    summary = _banquet_summary(season_id)
    if not summary:
        return ''
    config, week, groups, label = summary['config'], summary['week'], summary['groups'], summary['label']
    teams, team_by_bowler = summary['teams'], summary['team_by_bowler']

    header_bits = []
    if week and week.date:
        header_bits.append(week.date.strftime('%A, %B %d, %Y'))
    if config and config.start_time:
        header_bits.append(config.start_time)
    if config and config.location:
        header_bits.append(h.escape(config.location))
    if config and config.price is not None:
        header_bits.append(f'${float(config.price):.2f} per person')
    header_line = ' · '.join(b for b in header_bits if b)

    name_for = _email_name_map(groups)

    def section(title, items):
        count = len(items)
        if not items:
            body = '<div style="margin-left:1.5em"><em>(none)</em></div>'
        else:
            segments = _banquet_team_segments(items, name_for, team_by_bowler, teams)
            lines = []
            for seg_label, names in segments:
                names_html = ', '.join(h.escape(n) for n in names)
                lines.append(
                    f'<div style="margin-left:1.5em"><strong>{seg_label}:</strong> {names_html}</div>'
                )
            body = ''.join(lines)
        return f'<p style="margin-bottom:0.25em"><strong>{title} ({count}):</strong></p>{body}'

    return (
        f'<hr><p><strong>{h.escape(label)}</strong>'
        f'{("<br>" + header_line) if header_line else ""}</p>'
        + section('Attending &amp; paid', groups['yes_paid'])
        + section('Attending, not yet paid', groups['yes_unpaid'])
        + section('Not attending', groups['no'])
        + section('No response', groups['unknown'])
    )


def _banquet_block_text(season_id):
    """Plain-text block for the editable body textarea (ad-hoc flow)."""
    summary = _banquet_summary(season_id)
    if not summary:
        return ''
    config, week, groups, label = summary['config'], summary['week'], summary['groups'], summary['label']
    teams, team_by_bowler = summary['teams'], summary['team_by_bowler']

    header_bits = []
    if week and week.date:
        header_bits.append(week.date.strftime('%A, %B %d, %Y'))
    if config and config.start_time:
        header_bits.append(config.start_time)
    if config and config.location:
        header_bits.append(config.location)
    if config and config.price is not None:
        header_bits.append(f'${float(config.price):.2f} per person')
    header_line = ' · '.join(header_bits)

    name_for = _email_name_map(groups)

    def section_lines(title, items):
        out = [f'{title} ({len(items)}):']
        if not items:
            out.append('  (none)')
            return out
        for seg_label, names in _banquet_team_segments(items, name_for, team_by_bowler, teams):
            out.append(f'  {seg_label}: ' + ', '.join(names))
        return out

    lines = ['', '----', label]
    if header_line:
        lines.append(header_line)
    lines.append('')
    lines += section_lines('Attending & paid', groups['yes_paid'])
    lines += section_lines('Attending, not yet paid', groups['yes_unpaid'])
    lines += section_lines('Not attending', groups['no'])
    lines += section_lines('No response', groups['unknown'])
    return '\n'.join(lines)


def _fmt_points(p):
    return str(int(p)) if float(p).is_integer() else f'{p:g}'


def _week_team_points(season_id, week_num):
    """{team_id: points earned in this one week}; empty when no points are stored."""
    from models import TeamPoints
    totals = {}
    for tp in TeamPoints.query.filter_by(season_id=season_id, week_num=week_num).all():
        totals[tp.team_id] = totals.get(tp.team_id, 0) + tp.points_earned
    return totals


def _weekly_auto_text(above_avg, prizes, standings, week_num, week_points=None):
    """Plain-text notable bowling, weekly prizes and standings.

    Each standings line carries the team's season total and, when
    `week_points` has points for the week, what the team earned this week.

    The compose page puts this in the message box so it is part of the
    editable body, and what the editor sees is what gets sent.
    """
    sections = []
    if above_avg:
        lines = ['Notable bowling (30+ above average):']
        teams_seen = {}
        for r in above_avg:
            teams_seen.setdefault(r['team'].id, {'team': r['team'], 'bowlers': []})
            teams_seen[r['team'].id]['bowlers'].append(r)
        for g in sorted(teams_seen.values(), key=lambda g: g['team'].number):
            lines.append(f"{g['team'].name}:")
            for r in g['bowlers']:
                b = r['bowler']
                full = f'{b.first_name} {b.last_name}' if b.first_name else b.last_name
                nick = f' - {b.nickname}' if b.nickname else ''
                scores = '/'.join(str(x) for x in r['games'])
                lines.append(f"  {full}{nick} - {r['diff']} ({scores}-{r['handicap']})")
        sections.append('\n'.join(lines))
    if prizes:
        lines = ['Weekly Prizes:']
        for key, label in (('hg_hcp', 'High Game - Handicap'),
                           ('hg_scratch', 'High Game - Scratch'),
                           ('hs_hcp', 'High Series - Handicap'),
                           ('hs_scratch', 'High Series - Scratch')):
            cat = prizes.get(key)
            if cat and cat['winners']:
                names = ' / '.join(w['bowler'].last_name for w in cat['winners'])
                tie = ' (tie)' if len(cat['winners']) > 1 else ''
                lines.append(f"  {label}: {names}{tie} - {cat['score']}")
        sections.append('\n'.join(lines))
    if standings:
        lines = [f'Standings through Week {week_num}:']
        for s in standings:
            line = f"  {s['team'].name} - {_fmt_points(s['points'])}"
            if week_points:
                earned = week_points.get(s['team'].id, 0)
                line += f' ({_fmt_points(earned)} this week)'
            lines.append(line)
        sections.append('\n'.join(lines))
    return '\n\n'.join(sections)


def _build_email_html(body_text):
    """HTML email body from the reviewed plain text, line breaks and indents kept."""
    import html as h
    lines = []
    for line in h.escape(body_text).split('\n'):
        stripped = line.lstrip(' ')
        lines.append('&nbsp;' * (len(line) - len(stripped)) + stripped)
    return ('<html><body style="font-family:Arial,sans-serif;font-size:14px">\n'
            + '<br>\n'.join(lines) + '\n</body></html>')


def _generate_prizes_pdf(season_id, week_num, min_games=9, top10=False):
    """Render the prizes/standings page to PDF bytes via WeasyPrint.

    Uses the same `reports/week_prizes.html` template the navbar serves
    so the emailed PDF and the on-screen page can never drift apart.
    The template's @media print rules drive the print layout.
    """
    from weasyprint import HTML
    from flask import render_template as rt
    from routes.reports import build_week_prizes_context

    ctx = build_week_prizes_context(season_id, week_num, min_games=min_games, top10=top10)
    html_str = rt('reports/week_prizes.html', **ctx)
    return HTML(string=html_str).write_pdf()


# ── Backup & Restore ──────────────────────────────────────────────────────────

@admin_bp.route('/backup')
def backup_restore():
    import os
    from datetime import datetime
    from pathlib import Path
    from flask import current_app
    from config import get_db_path, get_backup_dir

    db_path = get_db_path()
    backup_dir = get_backup_dir()

    try:
        db_size_kb = round(os.path.getsize(db_path) / 1024, 1)
    except OSError:
        db_size_kb = '?'

    raw = sorted(backup_dir.glob('league-*.db'), reverse=True)
    backups = []
    for p in raw:
        try:
            size_kb = round(os.path.getsize(p) / 1024, 1)
            created = datetime.fromtimestamp(p.stat().st_mtime).strftime('%Y-%m-%d %H:%M')
        except OSError:
            size_kb, created = '?', '?'
        backups.append({'filename': p.name, 'size_kb': size_kb, 'created': created})

    return render_template('admin/backup_restore.html',
                           db_path=db_path,
                           db_size_kb=db_size_kb,
                           backup_dir=backup_dir,
                           backups=backups)


@admin_bp.route('/backup/now', methods=['POST'])
def backup_now():
    import shutil
    from datetime import datetime
    from pathlib import Path
    from config import get_db_path, get_backup_dir

    db_path = get_db_path()
    backup_dir = get_backup_dir()
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    dest = backup_dir / f'league-{stamp}.db'
    try:
        shutil.copy2(db_path, dest)
        flash(f'Backup created: {dest.name}', 'success')
    except Exception as e:
        flash(f'Backup failed: {e}', 'danger')
    return redirect(url_for('admin.backup_restore'))


@admin_bp.route('/backup/restore/<filename>', methods=['POST'])
def restore_backup(filename):
    import shutil
    from datetime import datetime
    from pathlib import Path
    from config import get_db_path, get_backup_dir

    backup_dir = get_backup_dir()
    src = backup_dir / filename
    if not src.exists() or not src.is_file():
        flash('Backup file not found.', 'danger')
        return redirect(url_for('admin.backup_restore'))

    db_path = get_db_path()
    # Save a pre-restore snapshot before overwriting
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    pre = backup_dir / f'league-{stamp}-pre-restore.db'
    try:
        shutil.copy2(db_path, pre)
        shutil.copy2(src, db_path)
        flash(f'Restored from {filename}. Previous DB saved as {pre.name}.', 'success')
    except Exception as e:
        flash(f'Restore failed: {e}', 'danger')
    return redirect(url_for('admin.backup_restore'))


# ---------------------------------------------------------------------------
# All Bowlers (cross-season admin view)
# ---------------------------------------------------------------------------

@admin_bp.route('/bowlers')
def all_bowlers():
    filter_mode = request.args.get('filter', 'active')  # 'active' or 'all'

    active_season = Season.query.filter_by(is_active=True).first()

    # Determine which bowlers to list
    if filter_mode == 'active' and active_season:
        active_ids = [r.bowler_id for r in
                      Roster.query.filter_by(season_id=active_season.id, active=True).all()]
        bowlers = (Bowler.query
                   .filter(Bowler.id.in_(active_ids))
                   .order_by(Bowler.last_name, Bowler.first_name)
                   .all())
    else:
        filter_mode = 'all'
        rostered_ids = [r.bowler_id for r in
                        Roster.query.with_entities(Roster.bowler_id).distinct().all()]
        bowlers = (Bowler.query
                   .filter(Bowler.id.in_(rostered_ids))
                   .order_by(Bowler.last_name, Bowler.first_name)
                   .all())

    # Full season history per bowler
    roster_map = {}
    for r in (Roster.query
              .join(Season)
              .order_by(Season.name)
              .all()):
        roster_map.setdefault(r.bowler_id, []).append(r)

    # Which bowlers are already on the current season's roster (any active flag)
    current_season_ids = set()
    if active_season:
        current_season_ids = {r.bowler_id for r in
                              Roster.query.filter_by(season_id=active_season.id).all()}

    return render_template('admin/all_bowlers.html',
                           bowlers=bowlers,
                           roster_map=roster_map,
                           active_season=active_season,
                           current_season_ids=current_season_ids,
                           filter_mode=filter_mode)


@admin_bp.route('/bowlers/<int:bowler_id>/send_otp', methods=['POST'])
def send_bowler_otp(bowler_id):
    from routes.auth import send_otp
    filter_mode = request.args.get('filter', 'active')
    bowler = Bowler.query.get_or_404(bowler_id)
    if not bowler.email:
        flash(f'No email on file for {bowler.display_name}.', 'warning')
        return redirect(url_for('admin.all_bowlers', filter=filter_mode))
    ok, err = send_otp(bowler)
    if ok:
        flash(f'Sign-in code sent to {bowler.email}.', 'success')
    else:
        flash(f'Failed to send OTP: {err}', 'danger')
    return redirect(url_for('admin.all_bowlers', filter=filter_mode))


# ---------------------------------------------------------------------------
# Tournament placement (historical results entry: 1st / 2nd / 3rd place)
# ---------------------------------------------------------------------------

@admin_bp.route('/seasons/<int:season_id>/tournament_placement', methods=['GET', 'POST'])
def tournament_placement(season_id):
    season = Season.query.get_or_404(season_id)

    # The 3 individual tournament weeks (not club_championship)
    indiv_weeks = (Week.query
                   .filter(Week.season_id == season_id,
                           Week.tournament_type.in_(['indiv_scratch', 'indiv_hcp_1', 'indiv_hcp_2']))
                   .order_by(Week.week_num)
                   .all())

    # Club championship finalists: first-half and second-half points leaders
    from calculations import get_team_standings
    first_half  = get_team_standings(season_id, half=1)
    second_half = get_team_standings(season_id, half=2)
    fh_winner = first_half[0]['team']  if first_half  else None
    sh_winner = second_half[0]['team'] if second_half else None
    if fh_winner and sh_winner and fh_winner.id == sh_winner.id:
        # Same team won both halves: they play the second-place second-half team
        finalist_teams = [fh_winner]
        if len(second_half) > 1:
            finalist_teams.append(second_half[1]['team'])
    else:
        finalist_teams = [t for t in [fh_winner, sh_winner] if t is not None]
    # Fall back to all season teams if points data isn't available
    if not finalist_teams:
        finalist_teams = Team.query.filter_by(season_id=season_id).order_by(Team.number).all()
    season_teams = finalist_teams

    # All roster bowlers for this season (active + inactive), for the dropdowns
    roster_bowlers = (Bowler.query
                      .join(Roster, Roster.bowler_id == Bowler.id)
                      .filter(Roster.season_id == season_id)
                      .order_by(Bowler.last_name, Bowler.first_name)
                      .all())

    if request.method == 'POST':
        # ── Individual tournament placements ──────────────────────
        PLACE_SCORES = {1: 300, 2: 200, 3: 100}

        for wk in indiv_weeks:
            tt = wk.tournament_type
            TournamentEntry.query.filter_by(season_id=season_id, week_num=wk.week_num).delete()

            has_entry = False
            for place, score in PLACE_SCORES.items():
                bowler_val = request.form.get(f'{tt}_place{place}', '').strip()
                if not bowler_val:
                    continue
                te = TournamentEntry(
                    season_id=season_id,
                    week_num=wk.week_num,
                    bowler_id=int(bowler_val),
                    handicap=0,
                    game1=score,
                    place=place,
                )
                db.session.add(te)
                has_entry = True

            if has_entry and not wk.is_entered:
                wk.is_entered = True

        # ── Club Championship team placements (place 1=first-half winner, 2=second-half winner)
        ClubChampionshipResult.query.filter_by(season_id=season_id).delete()
        for place in range(1, 3):
            team_val = request.form.get(f'club_place{place}', '').strip()
            if not team_val:
                continue
            db.session.add(ClubChampionshipResult(
                season_id=season_id,
                team_id=int(team_val),
                place=place,
            ))

        db.session.commit()
        cache.clear()  # bust Records cache so new placements are visible immediately
        flash('Tournament placements saved.', 'success')
        return redirect(url_for('admin.season_detail', season_id=season_id))

    # GET — pre-populate individual entries (sorted by game1 desc = placement order)
    existing = {}
    for wk in indiv_weeks:
        entries = (TournamentEntry.query
                   .filter_by(season_id=season_id, week_num=wk.week_num)
                   .order_by(TournamentEntry.game1.desc())
                   .all())
        existing[wk.tournament_type] = entries

    # GET — pre-populate club championship results
    club_results = {r.place: r for r in
                    ClubChampionshipResult.query.filter_by(season_id=season_id).all()}

    return render_template('admin/tournament_placement.html',
                           season=season,
                           indiv_weeks=indiv_weeks,
                           roster_bowlers=roster_bowlers,
                           existing=existing,
                           season_teams=season_teams,
                           club_results=club_results,
                           tournament_labels=season.tournament_labels)


@admin_bp.route('/activity')
def activity():
    from datetime import datetime, timedelta

    # Filters
    days      = request.args.get('days', 1, type=int)
    bowler_id = request.args.get('bowler_id', type=int)
    errors_only = request.args.get('errors_only') == '1'

    since = datetime.now() - timedelta(days=days)

    q = RequestLog.query.filter(RequestLog.timestamp >= since)
    if bowler_id:
        q = q.filter_by(bowler_id=bowler_id)
    if errors_only:
        q = q.filter(RequestLog.status_code >= 400)

    logs = q.order_by(RequestLog.timestamp.desc()).limit(500).all()

    # Summary stats for the selected window
    all_in_window = RequestLog.query.filter(RequestLog.timestamp >= since).all()
    total    = len(all_in_window)
    errors   = sum(1 for r in all_in_window if r.status_code >= 400)
    active_users = len({r.bowler_id for r in all_in_window if r.bowler_id})

    # Bowlers with any activity (for filter dropdown)
    active_bowler_ids = {r.bowler_id for r in all_in_window if r.bowler_id}
    bowlers_with_activity = (Bowler.query
                             .filter(Bowler.id.in_(active_bowler_ids))
                             .order_by(Bowler.last_name)
                             .all()) if active_bowler_ids else []

    return render_template('admin/activity.html',
                           logs=logs,
                           total=total,
                           errors=errors,
                           active_users=active_users,
                           bowlers_with_activity=bowlers_with_activity,
                           days=days,
                           bowler_id=bowler_id,
                           errors_only=errors_only)
