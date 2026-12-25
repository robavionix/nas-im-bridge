"""QQ must finish reading a paste before its contents are acknowledged."""
import ast
import secrets
import unittest
from pathlib import Path
from types import SimpleNamespace


SOURCE = ast.parse(Path('mobile/server.py').read_text(encoding='utf-8'))


class PasteReadbackTests(unittest.TestCase):
    def reader(self, content, client='qq'):
        selections = {'clipboard': content, 'primary': ''}
        editor = {'text': '', 'pending': True}
        commands = []

        def run(*args):
            commands.append(args)
            # The app handles the queued paste only after the next command.
            if editor['pending']:
                editor.update(text=selections['clipboard'], pending=False)
            if editor['text']:
                selections['primary'] = editor['text']
                if 'ctrl+c' in args:
                    selections['clipboard'] = editor['text']

        scope = {
            'secrets': secrets, 'time': SimpleNamespace(sleep=lambda _: None),
            'set_clipboard': lambda text, selection='clipboard': selections.update({selection: text}),
            'clipboard_text': lambda selection='clipboard': selections[selection],
            'native_click': lambda *args: None, 'input_point': lambda _: [1, 2], 'run': run,
        }
        node = next(n for n in SOURCE.body if isinstance(n, ast.FunctionDef) and n.name == 'input_content')
        exec(compile(ast.Module(body=[node], type_ignores=[]), 'readback', 'exec'), scope)
        return scope['input_content']({'client': client}), selections, commands

    def test_delayed_qq_paste_preserves_unicode_url_and_multiline(self):
        for content in ('https://example.invalid/path?a=1&b=2', '中文🙂\n第二行', 'x' * 5000):
            with self.subTest(content=content[:40]):
                value, selections, commands = self.reader(content)
                self.assertEqual(value, content)
                self.assertEqual(selections['clipboard'], content)
                self.assertNotIn('ctrl+c', commands[-1])

    def test_empty_qq_editor_is_empty_and_does_not_replace_clipboard(self):
        value, selections, _ = self.reader('')
        self.assertEqual(value, '')
        self.assertEqual(selections['clipboard'], '')

    def test_wechat_retains_its_copy_readback(self):
        _, _, commands = self.reader('text', client='wechat')
        self.assertIn('ctrl+c', commands[-1])

    def send_check(self, values, client='qq'):
        sender = next(n for n in ast.walk(SOURCE) if isinstance(n, ast.FunctionDef) and n.name == 'send'
                      and any(isinstance(x, ast.Name) and x.id == 'input_content' for x in ast.walk(n)))
        loop = next(n for n in sender.body if isinstance(n, ast.While))
        index = sender.body.index(loop)
        function = ast.FunctionDef(name='check', args=ast.arguments(posonlyargs=[], args=[], kwonlyargs=[],
            kw_defaults=[], defaults=[]), body=[sender.body[index-1], loop, ast.Return(ast.Constant(True))],
            decorator_list=[])
        tree = ast.fix_missing_locations(ast.Module(body=[function], type_ignores=[]))
        clock = {'now': 0., 'reads': 0}
        iterator = iter(values)
        last = [None]
        def read(_):
            clock['reads'] += 1
            clock['now'] += .12
            last[0] = next(iterator, last[0])
            return last[0]
        scope = {'current': {'client': client}, 'content': 'ready', 'input_content': read,
                 'time': SimpleNamespace(monotonic=lambda: clock['now'],
                                         sleep=lambda n: clock.update(now=clock['now']+n)),
                 'self': SimpleNamespace(reply=lambda status, **kw: status)}
        exec(compile(tree, 'send-check', 'exec'), scope)
        return scope['check'](), clock['reads']

    def test_delayed_qq_acknowledgment_retries_before_sending(self):
        self.assertEqual(self.send_check(['', None, 'ready']), (True, 3))

    def test_unacknowledged_paste_stays_blocked(self):
        result, reads = self.send_check([None])
        self.assertEqual(result, 409)
        self.assertGreater(reads, 1)
        self.assertLess(reads, 15)

    def test_wechat_does_not_retry_a_different_editor(self):
        self.assertEqual(self.send_check(['different'], 'wechat'), (409, 1))


if __name__ == '__main__':
    unittest.main()
