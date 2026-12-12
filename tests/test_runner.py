import ast
import json
import os
import plistlib
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lab import runner
from lab.policy import is_blocked, within_allowlist, safe_for_auto_merge
from lab.schedule import launchd_plist

REAL_RUN = subprocess.run
SOURCE = Path(__file__).resolve().parents[1]


class PolicyTests(unittest.TestCase):
    def test_python_311_syntax(self):
        for folder in ('lab', 'labs', 'tests'):
            for source in (SOURCE / folder).rglob('*.py'):
                ast.parse(source.read_text(), filename=str(source), feature_version=(3, 11))

    def test_numstat(self):
        self.assertEqual(runner.count_diff_lines('12\t3\ta\n0\t7\tb'), 22)
        self.assertEqual(runner.count_diff_lines(''), 0)
        for stat in ('-\t-\tbinary', 'garbage'):
            with self.assertRaises(ValueError):
                runner.count_diff_lines(stat)

    def test_paths(self):
        for path in ('../labs/x', '/labs/x', 'labs/../x', './labs/x', 'labs\\x'):
            self.assertTrue(is_blocked(path))
            self.assertFalse(within_allowlist(path, ['labs/']))
        for path in ('.github/x', '.env.local', 'lab/runner.py', 'docs/SECURITY.md', 'a/key.pem'):
            self.assertTrue(is_blocked(path), path)
        self.assertFalse(within_allowlist('labs-extra/x', ['labs/']))
        self.assertTrue(within_allowlist('labs/x', ['labs/']))
        self.assertFalse(within_allowlist('labs/x/y', ['labs/x']))

    def test_limits(self):
        task = {'risk': 'low', 'auto_merge_eligible': True, 'allowed_paths': ['labs/']}
        self.assertTrue(safe_for_auto_merge(task, ['labs/x'], 250, 8, 250)[0])
        self.assertFalse(safe_for_auto_merge(task, ['labs/x'], 251, 8, 250)[0])

    def test_schedule_and_xml_escaping(self):
        data = plistlib.loads(launchd_plist(Path('/tmp/A&B <lab>')))
        self.assertEqual([x['Weekday'] for x in data['StartCalendarInterval']], [1, 2, 3, 4, 5])
        self.assertTrue(all(x['Hour'] == 10 and x['Minute'] == 15 for x in data['StartCalendarInterval']))
        self.assertEqual(data['WorkingDirectory'], '/tmp/A&B <lab>')

    def test_cli_arguments(self):
        command = runner.codex_command({'codex_command': 'codex', 'codex_model': 'test'}, Path('/tmp/a b'))
        self.assertEqual(command[:4], ['codex', '--ask-for-approval', 'never', 'exec'])
        self.assertEqual(command[-3:], ['--model', 'test', '-'])

    def test_environment(self):
        with patch.dict(os.environ, {'APP_SECRET': 'secret', 'GH_TOKEN': 'token', 'PATH': '/bin'}):
            env = runner.child_environment()
        self.assertNotIn('APP_SECRET', env)
        self.assertNotIn('GH_TOKEN', env)
        self.assertEqual(env['PATH'], '/bin')


class StructuredLogTests(unittest.TestCase):
    def test_private_unique_logs_under_permissive_umask(self):
        with tempfile.TemporaryDirectory() as directory:
            previous = os.umask(0)
            try:
                first = runner.RunLog(Path(directory), 'task-1')
                first.close()
                second = runner.RunLog(Path(directory), 'task-1')
                second.close()
            finally:
                os.umask(previous)
            self.assertNotEqual(first.path, second.path)
            for path in Path(directory).glob('*.log'):
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                events = [json.loads(line) for line in path.read_text().splitlines()]
                self.assertEqual(events[0]['outcome'], 'started')
                self.assertEqual(events[-1]['outcome'], 'finished')
            self.assertEqual(runner.daily_runs(Path(directory)), 2)

    def test_log_creation_does_not_follow_symlink_or_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            log = runner.RunLog(Path(directory), 'task-1')
            log.close()
            original = log.path.read_bytes()
            with patch.object(runner.os, 'open', wraps=os.open) as opened:
                second = runner.RunLog(Path(directory), 'task-1')
                second.close()
                flags = opened.call_args.args[1]
            self.assertTrue(flags & os.O_EXCL)
            self.assertEqual(log.path.read_bytes(), original)

    def test_untrusted_pr_urls_are_omitted(self):
        for output in ('https://token@github.com/test/test/pull/1',
                       'https://github.com/test/test/pull/1?token=SECRET',
                       'https://github.com/test/test/pull/1#SECRET',
                       'https://github.com.evil/test/test/pull/1',
                       'https://github.com/test/test/pull/1\nSECRET',
                       'https://enterprise.invalid/test/test/pull/1', 'SECRET'):
            with self.subTest(output=output):
                self.assertIsNone(runner.safe_pr_url(output))
        self.assertEqual(runner.safe_pr_url('https://github.com/test/test/pull/1\n'),
                         'https://github.com/test/test/pull/1')

    def test_dynamic_exception_names_and_messages_are_omitted(self):
        with tempfile.TemporaryDirectory() as directory:
            log = runner.RunLog(Path(directory), 'task-1')
            secret_exception = type('SECRET_CLASS', (Exception,), {})
            with self.assertRaises(secret_exception):
                log.call('codex', lambda: self.raise_exception(secret_exception('SECRET_MESSAGE')))
            log.close()
            text = log.path.read_text()
            self.assertNotIn('SECRET', text)
            self.assertIn('unexpected_failure', text)

    @staticmethod
    def raise_exception(exc):
        raise exc


class TaskSelectionTests(unittest.TestCase):
    def test_manual_only_is_skipped_regardless_of_runtime_status(self):
        manual = {"id": "manual", "manual_only": True, "status": "todo"}
        automatic = {"id": "automatic", "status": "todo"}
        states_to_check = [{}, {"manual": {"manual_only": False}}]
        states_to_check += [{"manual": {"status": state, "manual_only": False}}
                            for state in ("todo", "running", "done", "needs_review", None)]
        for states in states_to_check:
            with self.subTest(states=states):
                self.assertIsNone(runner.select_task([manual], states))
                self.assertIs(runner.select_task([manual, automatic], states), automatic)

    def test_manual_only_is_skipped_when_state_file_is_missing(self):
        with tempfile.TemporaryDirectory() as temporary:
            with patch.object(runner, 'ROOT', Path(temporary)):
                self.assertIsNone(runner.select_task(
                    [{"id": "manual", "manual_only": True}], runner.load_state()))

    def test_completed_automatic_task_is_skipped(self):
        docs = {"id": "docs", "status": "todo"}
        tests = {"id": "tests", "status": "todo"}
        self.assertIs(runner.select_task([docs, tests], {"docs": {"status": "done"}}), tests)


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'repo'
        self.root.mkdir()
        self.patches = [patch.object(runner, 'ROOT', self.root), patch.object(runner, 'LOCK', self.root / '.lab-run.lock')]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        for name in ('config', 'tasks', 'prompts', 'labs'):
            (self.root / name).mkdir()
        settings = json.loads((SOURCE / 'config/settings.json').read_text())
        settings.update(worktree_dir='../trees', codex_command='fake-codex', max_runs_per_day=100)
        self.settings = settings
        self.task = {'id': 'task-1', 'title': 'Test task', 'description': 'A description',
                     'risk': 'low', 'auto_merge_eligible': True, 'allowed_paths': ['labs/'],
                     'validation': [], 'status': 'todo'}
        (self.root / 'config/settings.json').write_text(json.dumps(settings))
        (self.root / 'tasks/backlog.json').write_text(json.dumps([self.task]))
        (self.root / 'prompts/implement-task.md').write_text('{{TASK_JSON}}')
        (self.root / '.gitignore').write_text((SOURCE / '.gitignore').read_text())
        (self.root / 'labs/old.txt').write_text('old\n')
        self.git('init', '-b', 'main')
        self.git('config', 'user.name', 'Test')
        self.git('config', 'user.email', 'test@example.invalid')
        self.git('add', '.')
        self.git('commit', '-m', 'initial')
        remote = Path(self.tmp.name) / 'remote.git'
        REAL_RUN(['git', 'init', '--bare', str(remote)], capture_output=True, check=True)
        self.git('remote', 'add', 'origin', str(remote))
        self.action = lambda cwd: (cwd / 'labs/new.txt').write_text('one\ntwo\nthree\n')
        self.gh_commands = []
        self.gh_failure = False
        self.timeout = False

    def git(self, *args, cwd=None):
        return REAL_RUN(['git', *args], cwd=cwd or self.root, text=True,
                        capture_output=True, check=True).stdout.strip()

    def fake_process(self, command, **kwargs):
        if command[0] == 'fake-codex':
            if self.timeout:
                raise subprocess.TimeoutExpired(command, 1)
            self.action(Path(kwargs['cwd']))
            return subprocess.CompletedProcess(command, 0, 'SECRET OUTPUT', '')
        if command[0] == 'gh':
            self.gh_commands.append(command)
            return subprocess.CompletedProcess(command, int(self.gh_failure), 'https://github.com/test/test/pull/1\n', '')
        return REAL_RUN(command, **kwargs)

    def execute(self):
        with patch.object(runner.subprocess, 'run', side_effect=self.fake_process):
            return runner.run_once()

    def state(self):
        return runner.load_state()['task-1']['status']

    def log_records(self):
        return [json.loads(line) for path in (self.root / 'logs').glob('*.log')
                for line in path.read_text().splitlines()]

    def set_validation(self, command):
        self.task['validation'] = [command]
        (self.root / 'tasks/backlog.json').write_text(json.dumps([self.task]))
        self.git('add', '.')
        self.git('commit', '-m', 'validation setup')

    def test_structured_success_events(self):
        self.set_validation(['python3', '-c', 'pass'])
        self.assertEqual(self.execute(), 0)
        events = self.log_records()
        for event in events:
            self.assertEqual(event['task_id'], 'task-1')
            self.assertTrue(event['timestamp_utc'].endswith('+00:00'))
            self.assertGreaterEqual(event['duration_seconds'], 0)
        for stage in ('codex', 'validation', 'commit', 'push', 'pr_create'):
            completed = [event for event in events if event['stage'] == stage and event['outcome'] == 'succeeded']
            self.assertEqual(len(completed), 1)
            self.assertEqual(completed[0]['exit_code'], 0)
            self.assertEqual(completed[0]['command_id'], stage)
        validation = next(event for event in events if event['stage'] == 'validation')
        self.assertEqual(validation['validation_index'], 1)
        pr = next(event for event in events if event.get('pr_url'))
        self.assertEqual(pr['pr_url'], 'https://github.com/test/test/pull/1')
        self.assertEqual(len(list((self.root / 'logs').glob('*.log'))), 1)
        self.assertEqual(events[-1]['stage'], 'run')
        self.assertEqual(events[-1]['outcome'], 'finished')

    def test_agent_streams_are_omitted_even_on_failure(self):
        def process(command, **kwargs):
            if command[0] == 'fake-codex':
                return subprocess.CompletedProcess(command, 9, 'AGENT_STDOUT_SECRET', 'AGENT_STDERR_SECRET')
            return self.fake_process(command, **kwargs)
        with patch.object(runner.subprocess, 'run', side_effect=process):
            self.assertEqual(runner.run_once(), 1)
        text = json.dumps(self.log_records())
        self.assertNotIn('SECRET', text)
        event = next(e for e in self.log_records() if e['stage'] == 'codex' and e['outcome'] == 'failed')
        self.assertEqual(event['exit_code'], 9)

    def test_validation_streams_arguments_and_environment_are_omitted(self):
        self.set_validation(['SECRET_EXECUTABLE', '--token=ARGUMENT_SECRET'])
        def process(command, **kwargs):
            if command[0] == 'SECRET_EXECUTABLE':
                return subprocess.CompletedProcess(command, 7, 'VALIDATION_STDOUT_SECRET', 'VALIDATION_STDERR_SECRET')
            return self.fake_process(command, **kwargs)
        with patch.dict(os.environ, {'GH_TOKEN': 'ENV_SECRET'}):
            with patch.object(runner.subprocess, 'run', side_effect=process):
                self.assertEqual(runner.run_once(), 1)
        text = json.dumps(self.log_records())
        self.assertNotIn('SECRET', text)
        event = next(e for e in self.log_records() if e['stage'] == 'validation' and e['outcome'] == 'failed')
        self.assertEqual(event['exit_code'], 7)
        self.assertEqual(event['command_id'], 'validation')
        self.assertEqual(self.gh_commands, [])
        self.assertEqual(self.state(), 'needs_review')

    def test_timeout_exception_payload_is_omitted(self):
        def process(command, **kwargs):
            if command[0] == 'fake-codex':
                raise subprocess.TimeoutExpired(['SECRET_COMMAND'], 1,
                                                output='SECRET_OUTPUT', stderr='SECRET_STDERR')
            return self.fake_process(command, **kwargs)
        with patch.object(runner.subprocess, 'run', side_effect=process):
            self.assertEqual(runner.run_once(), 1)
        events = self.log_records()
        self.assertNotIn('SECRET', json.dumps(events))
        self.assertTrue(any(e.get('exception_category') == 'timeout' for e in events))
        self.assertEqual(events[-1]['outcome'], 'failed')
        self.assertFalse(runner.LOCK.exists())

    def test_validation_exception_text_and_arguments_are_omitted(self):
        self.set_validation(['SECRET_COMMAND', 'SECRET_ARGUMENT'])
        def process(command, **kwargs):
            if command[0] == 'SECRET_COMMAND':
                raise subprocess.CalledProcessError(8, command, output='SECRET_OUTPUT', stderr='SECRET_STDERR')
            return self.fake_process(command, **kwargs)
        with patch.object(runner.subprocess, 'run', side_effect=process):
            self.assertEqual(runner.run_once(), 1)
        events = self.log_records()
        self.assertNotIn('SECRET', json.dumps(events))
        self.assertTrue(any(e.get('exception_category') == 'command_failure' for e in events))
        failure = next(e for e in events if e.get('exception_category') == 'command_failure')
        self.assertEqual(failure['exit_code'], 8)

    def test_git_push_failure_is_logged_without_remote_output(self):
        def process(command, **kwargs):
            if command[0] == 'git' and 'push' in command:
                return subprocess.CompletedProcess(command, 23, 'REMOTE_SECRET', 'REMOTE_SECRET')
            return self.fake_process(command, **kwargs)
        with patch.object(runner.subprocess, 'run', side_effect=process):
            self.assertEqual(runner.run_once(), 1)
        events = self.log_records()
        self.assertNotIn('SECRET', json.dumps(events))
        event = next(e for e in events if e['stage'] == 'push' and e['outcome'] == 'failed')
        self.assertEqual(event['exit_code'], 23)
        self.assertEqual(event['exception_category'], 'git_failure')
        self.assertEqual(self.gh_commands, [])

    def test_pr_failure_streams_and_arguments_are_omitted(self):
        def process(command, **kwargs):
            if command[0] == 'gh':
                return subprocess.CompletedProcess(command, 6, 'PR_STDOUT_SECRET', 'PR_STDERR_SECRET')
            return self.fake_process(command, **kwargs)
        with patch.object(runner.subprocess, 'run', side_effect=process):
            self.assertEqual(runner.run_once(), 1)
        events = self.log_records()
        self.assertNotIn('SECRET', json.dumps(events))
        event = next(e for e in events if e['stage'] == 'pr_create' and e['outcome'] == 'failed')
        self.assertEqual(event['exit_code'], 6)
        self.assertEqual(self.state(), 'pr_failed')

    def test_unsafe_pr_output_is_not_logged_or_used_for_merge(self):
        def process(command, **kwargs):
            if command[0] == 'gh':
                self.gh_commands.append(command)
                return subprocess.CompletedProcess(command, 0,
                    'https://github.com/test/test/pull/1?token=PR_SECRET', '')
            return self.fake_process(command, **kwargs)
        with patch.object(runner.subprocess, 'run', side_effect=process):
            self.assertEqual(runner.run_once(), 0)
        self.assertNotIn('PR_SECRET', json.dumps(self.log_records()))
        self.assertFalse(any('pr_url' in e for e in self.log_records()))
        self.assertEqual(len(self.gh_commands), 1)
        self.assertEqual(self.state(), 'pr_open')

    def test_logging_initialization_failure_releases_lock_without_running_agent(self):
        with patch.object(runner, 'RunLog', side_effect=OSError('SECRET_STORAGE_ERROR')):
            with patch.object(runner, 'codex_command') as codex:
                self.assertEqual(self.execute(), 1)
                codex.assert_not_called()
        self.assertFalse(runner.LOCK.exists())
        self.assertEqual(self.gh_commands, [])

    def test_daily_limit_does_not_create_extra_log(self):
        with patch.object(runner, 'load_settings', return_value={**self.settings, 'max_runs_per_day': 1}):
            self.assertEqual(self.execute(), 0)
            runner.update_task(Path('unused'), [], 'task-1', 'todo')
            self.assertEqual(self.execute(), 0)
        self.assertEqual(len(list((self.root / 'logs').glob('*.log'))), 1)

    def test_manual_only_run_never_starts_agent_or_worktree(self):
        self.task['manual_only'] = True
        backlog = self.root / 'tasks/backlog.json'
        backlog.write_text(json.dumps([self.task]))
        self.git('add', '.')
        self.git('commit', '-m', 'manual-only setup')
        for states in (None, {'task-1': {'status': 'todo', 'manual_only': False}}):
            with self.subTest(states=states):
                state_path = self.root / '.lab-state.json'
                if states is not None:
                    state_path.write_text(json.dumps(states))
                original = state_path.read_bytes() if state_path.exists() else None
                with patch.object(runner, 'codex_command') as codex:
                    self.assertEqual(self.execute(), 0)
                    codex.assert_not_called()
                self.assertFalse((self.root.parent / 'trees').exists())
                self.assertEqual(self.gh_commands, [])
                self.assertEqual(state_path.read_bytes() if state_path.exists() else None, original)
                self.assertFalse(runner.LOCK.exists())

    def test_success_backlog_unchanged_and_no_reexecution(self):
        original = (self.root / 'tasks/backlog.json').read_bytes()
        self.assertEqual(self.execute(), 0)
        self.assertEqual(self.state(), 'pr_open')
        self.assertEqual(original, (self.root / 'tasks/backlog.json').read_bytes())
        self.assertEqual(self.git('status', '--porcelain'), '')
        self.assertEqual(len(self.gh_commands), 1)
        body = self.gh_commands[0][-1]
        self.assertIn('## Summary\n', body)
        self.assertNotIn('SECRET OUTPUT', ''.join(p.read_text() for p in (self.root / 'logs').glob('*')))
        self.assertEqual(self.execute(), 0)
        self.assertEqual(len(self.gh_commands), 1)

    def test_new_files_count_toward_limit_and_head_is_pinned(self):
        self.settings.update(auto_merge_low_risk=True, max_diff_lines=2)
        with patch.object(runner, 'load_settings', return_value=self.settings):
            self.assertEqual(self.execute(), 0)
        self.assertEqual(len(self.gh_commands), 1)
        # Reset local status explicitly, as an operator would after review.
        runner.update_task(Path('unused'), [], 'task-1', 'todo')
        self.settings['max_diff_lines'] = 10
        with patch.object(runner, 'load_settings', return_value=self.settings):
            self.assertEqual(self.execute(), 0)
        merge = self.gh_commands[-1]
        self.assertIn('--match-head-commit', merge)
        self.assertEqual(len(merge[merge.index('--match-head-commit') + 1]), 40)

    def test_timeout_retains_state_and_unlocks(self):
        self.timeout = True
        self.assertEqual(self.execute(), 1)
        self.assertEqual(self.state(), 'needs_review')
        self.assertFalse(runner.LOCK.exists())
        self.assertTrue(list((self.root.parent / 'trees').iterdir()))

    def test_pr_failure_preserves_branch(self):
        self.gh_failure = True
        self.assertEqual(self.execute(), 1)
        self.assertEqual(self.state(), 'pr_failed')
        self.assertIn('ai-lab/task-1', self.git('ls-remote', '--heads', 'origin'))

    def test_out_of_scope_and_symlink_rejected(self):
        self.action = lambda cwd: (cwd / 'labs/escape').symlink_to('/tmp')
        self.assertEqual(self.execute(), 1)
        self.assertEqual(self.state(), 'needs_review')
        self.assertEqual(self.gh_commands, [])

    def test_validation_changes_rechecked(self):
        self.task['validation'] = [['python3', '-c', "from pathlib import Path; Path('outside.txt').write_text('x')"]]
        (self.root / 'tasks/backlog.json').write_text(json.dumps([self.task]))
        self.git('add', '.')
        self.git('commit', '-m', 'validation setup')
        self.assertEqual(self.execute(), 1)
        self.assertEqual(self.gh_commands, [])

    def test_rename_source_checked(self):
        self.action = lambda cwd: (cwd / 'prompts/implement-task.md').rename(cwd / 'labs/moved.txt')
        self.assertEqual(self.execute(), 1)
        self.assertEqual(self.gh_commands, [])

    def test_existing_worktree_never_deleted(self):
        old = self.root.parent / 'trees/task-1'
        old.mkdir(parents=True)
        (old / 'keep').write_text('important')
        self.assertEqual(self.execute(), 0)
        self.assertEqual((old / 'keep').read_text(), 'important')

    def test_codex_failure(self):
        def fail(command, **kwargs):
            if command[0] == 'fake-codex':
                return subprocess.CompletedProcess(command, 1, 'secret', 'secret')
            return REAL_RUN(command, **kwargs)
        with patch.object(runner.subprocess, 'run', side_effect=fail):
            self.assertEqual(runner.run_once(), 1)
        self.assertEqual(self.state(), 'blocked')
        self.assertFalse(runner.LOCK.exists())

    def test_agent_branch_switch_is_rejected(self):
        def switch(cwd):
            self.git('switch', '-c', 'unexpected', cwd=cwd)
            (cwd / 'labs/new.txt').write_text('new')
        self.action = switch
        self.assertEqual(self.execute(), 1)
        self.assertEqual(self.state(), 'needs_review')
        self.assertEqual(self.gh_commands, [])

    def test_validation_can_remove_all_changes(self):
        self.task['validation'] = [['python3', '-c', "from pathlib import Path; Path('labs/new.txt').unlink()"]]
        (self.root / 'tasks/backlog.json').write_text(json.dumps([self.task]))
        self.git('add', '.')
        self.git('commit', '-m', 'validation setup')
        self.assertEqual(self.execute(), 0)
        self.assertEqual(self.state(), 'done')
        self.assertEqual(self.gh_commands, [])

    def test_agent_commit_is_rejected(self):
        def commit(cwd):
            (cwd / 'labs/new.txt').write_text('new')
            self.git('add', '.', cwd=cwd)
            self.git('commit', '-m', 'unauthorized', cwd=cwd)
        self.action = commit
        self.assertEqual(self.execute(), 1)
        self.assertEqual(self.gh_commands, [])

    def test_hidden_index_change_is_not_committed(self):
        def stage(cwd):
            (cwd / 'labs/new.txt').write_text('new')
            policy = cwd / 'config/settings.json'
            original = policy.read_text()
            policy.write_text('{}')
            self.git('add', 'config/settings.json', cwd=cwd)
            policy.write_text(original)
        self.action = stage
        self.assertEqual(self.execute(), 0)
        tree = next((self.root.parent / 'trees').iterdir())
        self.assertEqual(self.git('diff', '--name-only', 'main', 'HEAD', cwd=tree), 'labs/new.txt')

    def test_real_numstat_additions_and_deletions(self):
        (self.root / 'labs/old.txt').write_text('replacement\nextra\n')
        self.git('add', '.')
        stat = self.git('diff', '--cached', '--numstat')
        self.assertEqual(runner.count_diff_lines(stat), 3)

    def test_lock_excludes_overlapping_runs(self):
        self.assertTrue(runner.acquire_lock())
        self.assertEqual(self.execute(), 2)
        self.assertTrue(runner.LOCK.exists())
        runner.release_lock()


if __name__ == '__main__':
    unittest.main()
