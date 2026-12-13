# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright David Lewis
"""
Cancel on the email review page returns to the compose step with the draft.

The ad-hoc flow composes in the Send Email modal on the season page. Cancel
on its review page posts the draft back to the season page, which reopens
the modal holding the subject and body as edited on the review page and the
recipient choices as made in the modal.

The tests build their own season in an empty scratch database and stub the
Graph send. Run this module on its own:
    python3 -m unittest tests.test_email_cancel
"""

import os
import re
import sys
import tempfile
import unittest
from datetime import date

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

_SCRATCH = tempfile.mkdtemp(prefix='bowling-test-')
os.environ['BOWLING_DB_DIR'] = _SCRATCH

from app import create_app
from models import db, Bowler, Roster, Season, Team
import routes.admin as admin


def _hidden_inputs(html):
    """name -> value for every hidden input inside the review form."""
    form = html[html.index('id="emailReviewForm"'):]
    return dict(re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)">', form))


class EmailCancelTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        if _SCRATCH not in cls.app.config['SQLALCHEMY_DATABASE_URI']:
            raise unittest.SkipTest('Not on the scratch database; run this module alone.')
        cls.app.config['GRAPH_CLIENT_ID'] = 'test'      # the modal renders only when set
        cls.ctx = cls.app.app_context()
        cls.ctx.push()

        season = Season(name='test-email-cancel', start_date=date(2000, 9, 1),
                        num_weeks=22, is_active=False)
        db.session.add(season)
        db.session.flush()
        cls.sid = season.id
        cls.team = Team(season_id=cls.sid, number=1, name='Team 1')
        db.session.add(cls.team)
        db.session.flush()
        cls.bowler_ids = []
        for n in range(3):
            b = Bowler(last_name=f'Mail{n}', first_name='T',
                       email=f'mail{n}@example.invalid', is_editor=(n == 0))
            db.session.add(b)
            db.session.flush()
            db.session.add(Roster(bowler_id=b.id, season_id=cls.sid,
                                  team_id=cls.team.id, active=True))
            cls.bowler_ids.append(b.id)
        db.session.commit()
        cls.team_id = cls.team.id
        cls.season_path = f'/admin/seasons/{cls.sid}'

        cls.sent = []
        cls._real_send = admin._send_via_graph
        admin._send_via_graph = lambda *a, **k: cls.sent.append((a, k))

    @classmethod
    def tearDownClass(cls):
        admin._send_via_graph = cls._real_send
        db.session.remove()
        cls.ctx.pop()

    def setUp(self):
        self.sent.clear()
        self.client = self.app.test_client()
        with self.client.session_transaction() as sess:
            sess['_user_id'] = str(self.bowler_ids[0])
            sess['_fresh'] = True

    def _review(self, **form):
        data = {'subject': 'Typed subject', 'body': 'Typed body', **form}
        resp = self.client.post(f'{self.season_path}/send-email', data=data)
        self.assertEqual(resp.status_code, 200)
        return resp.get_data(as_text=True)

    def _cancel(self, review_html, **edits):
        m = re.search(r'name="back_to_compose" value="1"\s+formaction="([^"]+)"', review_html)
        self.assertIsNotNone(m, 'review page has no Cancel-to-compose button')
        data = {**_hidden_inputs(review_html), 'back_to_compose': '1',
                'subject': 'Typed subject', 'body': 'Typed body',
                'to_emails': '', 'cc_emails': '', 'bcc_emails': '', **edits}
        url = m.group(1).replace('&amp;', '&')
        resp = self.client.post(url, data=data)
        self.assertEqual(resp.status_code, 200)
        return url, resp.get_data(as_text=True)

    def test_cancel_reopens_modal_with_draft(self):
        review = self._review(recipient_mode='team', team_id=str(self.team_id),
                              attach_roster='1',
                              next=f'{self.season_path}?roster_filter=all')
        token = _hidden_inputs(review)['attach_token']
        self.assertTrue((admin._attach_root() / token).exists())

        url, page = self._cancel(review, subject='Edited subject',
                                 body='Edited body\nsecond line')
        self.assertEqual(url, f'{self.season_path}?roster_filter=all')
        self.assertIn('value="Edited subject"', page)
        self.assertIn('Edited body\nsecond line</textarea>', page)
        self.assertRegex(page, r'id="rm_team" value="team" checked')
        self.assertNotRegex(page, r'id="rm_selected" value="selected" checked')
        self.assertRegex(page, rf'<option value="{self.team_id}" selected')
        self.assertRegex(page, r'id="attachRoster" value="1" checked')
        self.assertNotRegex(page, r'id="bccRecipients" value="1" checked')   # was unchecked
        self.assertIn("getOrCreateInstance(document.getElementById('emailModal')).show()", page)
        self.assertEqual(self.sent, [])
        self.assertFalse((admin._attach_root() / token).exists())

    def test_cancel_restores_selected_bowlers(self):
        picked = self.bowler_ids[1:]
        review = self._review(recipient_mode='selected', bcc_recipients='1',
                              bowler_ids=[str(i) for i in picked])
        _url, page = self._cancel(review)
        self.assertIn(f'var ids = {picked!r}'.replace("'", ''), page)
        self.assertRegex(page, r'id="rm_selected" value="selected" checked')
        self.assertRegex(page, r'id="bccRecipients" value="1" checked')

    def test_fresh_season_page_has_empty_modal(self):
        page = self.client.get(self.season_path).get_data(as_text=True)
        self.assertIn('id="emailBody" name="body" rows="8" required></textarea>', page)
        self.assertNotIn('getOrCreateInstance', page)
        self.assertRegex(page, r'id="bccRecipients" value="1" checked')

    def test_confirmed_send_still_sends_once(self):
        review = self._review(recipient_mode='all_active', bcc_recipients='1',
                              next=f'{self.season_path}?roster_filter=all')
        data = {**_hidden_inputs(review), 'subject': 'Typed subject', 'body': 'Typed body',
                'to_emails': '', 'cc_emails': '',
                'bcc_emails': '\n'.join(f'mail{n}@example.invalid' for n in range(3))}
        for _ in range(2):                      # the second POST is a double click
            resp = self.client.post(f'{self.season_path}/send-email', data=data)
            self.assertEqual(resp.status_code, 302)
            self.assertTrue(resp.headers['Location'].endswith('?roster_filter=all'))
        self.assertEqual(len(self.sent), 1)

    def test_other_post_to_season_page_redirects(self):
        resp = self.client.post(self.season_path, data={'x': '1'})
        self.assertEqual(resp.status_code, 302)


if __name__ == '__main__':
    unittest.main()
