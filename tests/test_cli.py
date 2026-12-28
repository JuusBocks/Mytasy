from contextlib import redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
import json
import tempfile
from pathlib import Path
import unittest
from unittest.mock import MagicMock, patch

from mytasy.__main__ import main
from mytasy.collector import ESPN, NoRedirect
from mytasy.demo import fixture
from mytasy.explain import explain


class InterfaceTests(unittest.TestCase):
    def call_main(self, *args):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(args)
        return code, out.getvalue(), err.getvalue()

    def test_demo_is_offline_and_keeps_private_identifiers_out(self):
        with patch('mytasy.__main__.explain') as mock:
            code, out, err = self.call_main('--demo')
        mock.assert_not_called()
        self.assertEqual(code, 0, err)
        brief = json.loads(out)
        self.assertEqual(brief['score'], {'ours': 20, 'opponent': 21})
        self.assertFalse(brief['action_taken'])
        for key in ('league_id', 'team_id', 'team', 'standings', 'roster'):
            self.assertNotIn(key, brief)

    def test_compact_output_preserves_all_evidence(self):
        code, compact, err = self.call_main('--demo')
        self.assertEqual(code, 0, err)
        code, pretty, err = self.call_main('--demo', '--pretty')
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(compact), json.loads(pretty))
        self.assertLess(len(compact), len(pretty))

    def test_peer_activity_brief_is_anonymous_but_private_report_is_detailed(self):
        code, out, err = self.call_main('--demo')
        self.assertEqual(code, 0, err)
        brief=json.loads(out)
        self.assertEqual(brief['acquisition_activity']['own_season_adds'], 2)
        self.assertEqual(brief['acquisition_activity']['opponent_season_adds'], 8)
        self.assertEqual(brief['acquisition_activity']['recent_peer_move_count'], 1)
        self.assertNotIn('fictional-transaction',out)
        self.assertNotIn('Player 3',out)
        code, report, err=self.call_main('--demo','--format','report')
        self.assertEqual(code,0,err)
        self.assertEqual(json.loads(report)['competitor_activity']['recent_peer_moves'][0]['id'],'fictional-transaction')

    def test_snapshot_cli_retains_report_if_provider_unavailable(self):
        with tempfile.TemporaryDirectory() as folder:
            snap = Path(folder)/'snapshot.json'
            snap.write_text(json.dumps(fixture()))
            with patch('mytasy.__main__.explain', side_effect=OSError):
                code, out, err = self.call_main('--snapshot', str(snap), '--explain-with',
                                                'claude', '--model', 'test-model')
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)['explanation_status'], 'unavailable')
        self.assertEqual(json.loads(out)['decision'], 'BLOCKED')

    def test_malformed_snapshot_reports_error_without_path(self):
        with tempfile.TemporaryDirectory() as folder:
            snap = Path(folder)/'synthetic-sensitive-path.json'
            snap.write_text('not-json')
            code, out, err = self.call_main('--snapshot', str(snap))
        self.assertEqual(code, 1)
        self.assertFalse(out)
        self.assertNotIn(snap.name, err)

    def test_espn_uses_get_and_does_not_send_cookie_to_season_endpoint(self):
        espn = ESPN(2027, 100, 'synthetic-cookie')
        espn.opener = MagicMock()
        espn.opener.open.side_effect = [BytesIO(b'{}'), BytesIO(b'{}')]
        espn.get(['mTeam'])
        espn.get(['mSettings'], season_level=True)
        local = espn.opener.open.call_args_list[0].args[0]
        public = espn.opener.open.call_args_list[1].args[0]
        self.assertEqual(local.get_method(), 'GET')
        self.assertEqual(local.get_header('Cookie'), 'synthetic-cookie')
        self.assertIsNone(public.get_header('Cookie'))
        self.assertIsNone(NoRedirect().redirect_request())


class ProviderTests(unittest.TestCase):
    def test_both_provider_request_shapes_without_network(self):
        for provider, url, key, result in [
            ('openai','https://api.openai.com/v1/responses','OPENAI_API_KEY',
             {'output':[{'type':'message','content':[{'type':'output_text','text':'Hold.'}]}]}),
            ('claude','https://api.anthropic.com/v1/messages','ANTHROPIC_API_KEY',
             {'content':[{'type':'text','text':'Hold.'}]}),
        ]:
            with self.subTest(provider=provider), patch.dict('os.environ', {key:'fictional-test-key'}), \
                    patch('mytasy.explain.build_opener') as opener:
                opener.return_value.open.return_value = BytesIO(json.dumps(result).encode())
                self.assertEqual(explain({'decision':'HOLD'}, provider, 'test-model'), 'Hold.')
                req = opener.return_value.open.call_args.args[0]
            body = json.loads(req.data)
            self.assertEqual(req.full_url, url)
            self.assertEqual(req.get_method(), 'POST')
            self.assertNotIn('tools', body)
            self.assertNotIn('fictional-test-key', req.data.decode())
            if provider == 'openai':
                self.assertFalse(body['store'])


if __name__ == '__main__':
    unittest.main()
