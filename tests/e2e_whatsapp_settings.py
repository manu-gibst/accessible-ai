"""Isolated browser check for saving WhatsApp recipients; sends no messages."""

import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

from playwright.sync_api import sync_playwright, expect


SERVER = r'''
import asyncio
from pathlib import Path
import re
import sys
from accessible_ai.server import Application
from accessible_ai.state import ResponseState
from accessible_ai.whatsapp import WhatsAppDelivery
import accessible_ai.whatsapp as whatsapp_module

# Match the strict validator still running on the live PC before its next restart.
def strict_numbers(values):
    result = []
    for value in values:
        number = re.sub(r"[\s().-]", "", value)
        if not re.fullmatch(r"\+[1-9][0-9]{7,14}", number):
            raise ValueError('Each WhatsApp number must start with + and include its country code.')
        if number not in result:
            result.append(number)
    return result
whatsapp_module.normalize_numbers = strict_numbers

class Provider:
    async def generate(self, *_):
        return 'Unused demo answer'

async def fake_send(*_):
    raise AssertionError('This browser test must not send WhatsApp messages')

app = Application(ResponseState(), Provider(), token='test-token-123456789',
                  whatsapp=WhatsAppDelivery(Path(sys.argv[2]), send=fake_send))
asyncio.run(app.run('127.0.0.1', int(sys.argv[1])))
'''


def main():
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / 'recipients.json'
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            port = listener.getsockname()[1]
        process = subprocess.Popen(
            [sys.executable, '-c', SERVER, str(port), str(path)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=0x08000000 if sys.platform == 'win32' else 0,
        )
        try:
            for _ in range(100):
                try:
                    with socket.create_connection(('127.0.0.1', port), timeout=.2):
                        break
                except OSError:
                    if process.poll() is not None:
                        raise RuntimeError('Isolated app exited before startup')
                    time.sleep(.1)
            else:
                raise RuntimeError('Isolated app did not start')

            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(channel='msedge', headless=True)
                try:
                    page = browser.new_page(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
                    page.goto(f'http://127.0.0.1:{port}/classic?token=test-token-123456789')
                    expect(page.locator('#connection')).to_have_text('Connected')
                    page.locator('#settings-toggle').click()
                    expect(page.locator('#whatsapp-save')).to_be_enabled()
                    page.locator('#whatsapp-numbers').fill('+12345678901')
                    page.locator('#whatsapp-save').click()
                    expect(page.locator('#whatsapp-message')).to_contain_text('1 WhatsApp number saved')
                    assert json.loads(path.read_text()) == {'numbers': ['+12345678901']}
                    page.reload()
                    page.locator('#settings-toggle').click()
                    expect(page.locator('#whatsapp-numbers')).to_have_value('+12345678901')
                    page.locator('#whatsapp-numbers').fill('')
                    page.locator('#whatsapp-save').click()
                    expect(page.locator('#whatsapp-message')).to_contain_text('0 WhatsApp numbers saved')
                    assert json.loads(path.read_text()) == {'numbers': []}
                    page.evaluate("localStorage.setItem('accessible-ai-backend', 'cloud')")
                    page.evaluate("localStorage.setItem('accessible-ai-camera-capture-mode', 'true')")
                    page.reload()
                    expect(page.locator('#capture-screen')).to_be_visible()
                    page.locator('#capture-settings').click()
                    expect(page.locator('#knowledge-settings')).to_be_visible()
                    expect(page.locator('#whatsapp-save')).to_be_enabled()
                    page.locator('#whatsapp-numbers').fill('＋85212345678\u200b')
                    page.locator('#whatsapp-save').click()
                    expect(page.locator('#whatsapp-message')).to_contain_text('1 WhatsApp number saved')
                    assert json.loads(path.read_text()) == {'numbers': ['+85212345678']}
                    page.reload()
                    page.locator('#capture-settings').click()
                    expect(page.locator('#whatsapp-numbers')).to_have_value('+85212345678')
                    print('WhatsApp settings save, reload, clear, cloud camera mode, and phone keyboard characters passed; no message sent.')
                finally:
                    browser.close()
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


if __name__ == '__main__':
    main()
