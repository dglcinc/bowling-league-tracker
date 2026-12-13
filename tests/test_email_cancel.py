# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright David Lewis
"""
An email draft survives Cancel and a failed send.

The ad-hoc flow composes in the Send Email modal on the season page. Cancel
on its review page posts the draft back to the season page, which reopens
the modal holding the subject, body, addresses and files as left on the
review page and the recipient choices as made in the modal. The weekly flow
does the same with its compose page. A send that fails, in any flow, renders
the review page again holding what was submitted.

The tests build their own season in an empty scratch database and stub the
Graph send. Run this module on its own:
    python3 -m unittest tests.test_email_cancel
"""

import io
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
from models import db, Bowler, Roster, Season, Team, Week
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
        db.session.add(Week(season_id=cls.sid, week_num=1, date=date(2000, 9, 1)))
        db.session.commit()
        cls.team_id = cls.team.id
        cls.season_path = f'/admin/seasons/{cls.sid}'

        cls.sent = []
        cls._real_send = admin._send_via_graph
        cls.fail_send = False

        def fake_send(*a, **k):
            if cls.fail_send:
                raise RuntimeError('graph is down')
            cls.sent.append((a, k))
        admin._send_via_graph = fake_send

    @classmethod
    def tearDownClass(cls):
        admin._send_via_graph = cls._real_send
        db.session.remove()
        cls.ctx.pop()

    def setUp(self):
        self.sent.clear()
        type(self).fail_send = False
        self.client = self.app.test_client()
        with self.client.session_transaction() as sess:
            sess['_user_id'] = str(self.bowler_ids[0])
            sess['_fresh'] = True

    def _review(self, **form):
        data = {'subject': 'Typed subject', 'body': 'Typed body', **form}
        resp = self.client.post(f'{self.season_path}/send-email', data=data)
        self.assertEqual(resp.status_code, 200)
        return resp.get_data(as_text=True)

    def _modal_fields(self, page):
        """The hidden draft fields and kept-file boxes the reopened modal posts."""
        form = page[page.index('id="emailForm"'):]
        form = form[:form.index('</form>')]
        data = dict(re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)">', form))
        data = {k: v.replace('&#10;', '\n') for k, v in data.items()}
        data['keep_attach'] = re.findall(r'name="keep_attach" value="(\d+)"', form)
        return data

    def _send(self, review_html, url=None, **edits):
        data = {**_hidden_inputs(review_html), 'subject': 'Typed subject',
                'body': 'Typed body', 'to_emails': '', 'cc_emails': '',
                'bcc_emails': 'mail1@example.invalid',
                'keep_attach': re.findall(r'name="keep_attach" value="(\d+)"', review_html),
                **edits}
        return self.client.post(url or f'{self.season_path}/send-email', data=data)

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


    def test_cancel_keeps_attachments_and_edited_addresses(self):
        review = self._review(recipient_mode='all_active', bcc_recipients='1',
                              attachments=[(io.BytesIO(b'one'), 'one.txt'),
                                           (io.BytesIO(b'two'), 'two.txt')])
        _url, page = self._cancel(review, bcc_emails='only@example.invalid',
                                  keep_attach=['0', '1'], keep_attach_listed='1')
        self.assertIn('one.txt', page)
        self.assertIn('two.txt', page)
        fields = self._modal_fields(page)
        self.assertEqual(fields['draft_bcc'], 'only@example.invalid')

        # Review again with one file unticked and the recipient choices unchanged.
        fields['keep_attach'] = ['1']
        review2 = self._review(recipient_mode='all_active', bcc_recipients='1', **fields)
        self.assertIn('only@example.invalid</textarea>', review2)
        self.assertNotIn('mail1@example.invalid', review2)
        self.assertNotIn('one.txt', review2)
        resp = self._send(review2, bcc_emails='only@example.invalid')
        self.assertEqual(resp.status_code, 302)
        (args, kwargs), = self.sent
        self.assertEqual([(n, d) for n, _c, d in kwargs['attachments']], [('two.txt', b'two')])

        # A changed recipient choice rebuilds the addresses.
        review3 = self._review(recipient_mode='team', team_id=str(self.team_id),
                               bcc_recipients='1',
                               **{k: v for k, v in fields.items() if k.startswith('draft_')})
        self.assertIn('mail1@example.invalid', review3)
        self.assertNotIn('only@example.invalid', review3)

    def test_failed_send_keeps_the_review_page(self):
        review = self._review(recipient_mode='all_active', bcc_recipients='1',
                              next=f'{self.season_path}?roster_filter=all',
                              attachments=[(io.BytesIO(b'one'), 'one.txt')])
        type(self).fail_send = True
        resp = self._send(review, subject='Edited subject', body='Edited body',
                          bcc_emails='only@example.invalid')
        self.assertEqual(resp.status_code, 200)
        again = resp.get_data(as_text=True)
        self.assertIn('graph is down', again)
        self.assertIn('value="Edited subject"', again)
        self.assertIn('Edited body</textarea>', again)
        self.assertIn('only@example.invalid</textarea>', again)
        self.assertIn('one.txt', again)
        self.assertNotEqual(_hidden_inputs(again)['attach_token'],
                            _hidden_inputs(review)['attach_token'])
        self.assertEqual(_hidden_inputs(again)['next'], f'{self.season_path}?roster_filter=all')

        type(self).fail_send = False
        resp = self._send(again, subject='Edited subject', body='Edited body',
                          bcc_emails='only@example.invalid')
        self.assertEqual(resp.status_code, 302)
        (args, kwargs), = self.sent
        self.assertEqual(args[1], 'Edited subject')
        self.assertEqual([n for n, _c, _d in kwargs['attachments']], ['one.txt'])

    def test_missing_recipients_keeps_the_review_page(self):
        review = self._review(recipient_mode='all_active', bcc_recipients='1')
        resp = self._send(review, body='Edited body', bcc_emails='')
        self.assertEqual(resp.status_code, 200)
        self.assertIn('Edited body</textarea>', resp.get_data(as_text=True))
        self.assertEqual(self.sent, [])

    def test_refused_draft_reopens_the_modal(self):
        resp = self.client.post(f'{self.season_path}/send-email', data={
            'subject': 'Typed subject', 'body': 'Typed body', 'recipient_mode': 'selected',
            'include_banquet': '1', 'next': f'{self.season_path}?roster_filter=all',
            'attachments': [(io.BytesIO(b'one'), 'one.txt')]})
        self.assertEqual(resp.status_code, 200)
        page = resp.get_data(as_text=True)
        self.assertIn('No recipients with email addresses found.', page)
        self.assertIn('Typed body</textarea>', page)
        self.assertIn('one.txt', page)
        self.assertRegex(page, r'id="includeBanquet" value="1" checked')
        self.assertIn(f'name="next" value="{self.season_path}?roster_filter=all"', page)
        self.assertIn('getOrCreateInstance', page)

    def test_weekly_cancel_keeps_bcc_and_failed_send_keeps_review(self):
        url = f'{self.season_path}/week/1/email'
        compose = {'subject': 'Weekly', 'body_text': 'Weekly body', 'to_emails': '',
                   'cc_emails': '', 'bcc_scope': 'all', 'pdf_min_games': '9'}
        review = self.client.post(url, data=compose).get_data(as_text=True)
        self.assertIn('mail1@example.invalid', review)

        hidden = _hidden_inputs(review)
        back = self.client.post(url, data={
            **hidden, 'back_to_compose': '1', 'subject': 'Weekly', 'body': 'Edited weekly',
            'to_emails': '', 'cc_emails': '', 'bcc_emails': 'only@example.invalid',
        }).get_data(as_text=True)
        self.assertIn('Edited weekly</textarea>', back)
        self.assertIn('name="draft_bcc" value="only@example.invalid"', back)
        sig = re.search(r'name="draft_sig" value="([^"]*)"', back).group(1)

        review2 = self.client.post(url, data={
            **compose, 'body_text': 'Edited weekly',
            'draft_bcc': 'only@example.invalid', 'draft_sig': sig}).get_data(as_text=True)
        self.assertIn('only@example.invalid</textarea>', review2)
        self.assertNotIn('mail1@example.invalid', review2)

        type(self).fail_send = True
        resp = self._send(review2, url=url, subject='Weekly', body='Edited weekly',
                          bcc_emails='only@example.invalid')
        self.assertEqual(resp.status_code, 200)
        again = resp.get_data(as_text=True)
        self.assertIn('graph is down', again)
        self.assertIn('Edited weekly</textarea>', again)
        self.assertIn('Review Weekly Email', again)

    def test_payment_email_failed_send_keeps_review(self):
        url = f'{self.season_path}/payments/email'
        review = self.client.get(url).get_data(as_text=True)
        type(self).fail_send = True
        resp = self._send(review, url=url, body='Edited dues note')
        self.assertEqual(resp.status_code, 200)
        again = resp.get_data(as_text=True)
        self.assertIn('Edited dues note</textarea>', again)
        self.assertIn('Payment Report Email', again)


if __name__ == '__main__':
    unittest.main()
