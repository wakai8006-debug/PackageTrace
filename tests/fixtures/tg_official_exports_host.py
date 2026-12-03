"""Offline-only fixture for official export intake. Never uses real TG accounts."""
from pathlib import Path
import os
import sys

root = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(root / 'modules/telegram-forensics/engine'),
               str(root / 'modules/telegram-forensics/tests'), str(root / 'sdk/python_runtime')]
from service_host import run


def factory(data):
    os.environ['PACKAGETRACE_TG_DATA'] = str(data)
    import main
    app, shutdown = main.factory(data, isolated=False)
    from apkfx import telegram_mgr as tm
    from test_official_exports import OfficialExportTests
    sample = OfficialExportTests()
    sample.root = data
    json_dir = sample.json_export()
    html_dir = sample.html_export()
    tm.create_case('OFFICIAL-TEST', title='官方导出功能测试')
    def no_network(*args, **kwargs):
        raise AssertionError('Offline import must not create a Telegram client')
    tm._telethon_client = no_network

    @app.get('/fixture/directories')
    def directories():
        return {'json': str(json_dir), 'html': str(html_dir)}

    return app, shutdown


run(factory, 'telegram.forensics', str(root / 'modules/telegram-forensics/ui'))
