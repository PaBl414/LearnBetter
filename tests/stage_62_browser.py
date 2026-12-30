"""Run the account learning journey over HTTP in Chromium or Firefox."""

import argparse
import asyncio
from base64 import b64decode
from contextlib import contextmanager, ExitStack, nullcontext, suppress
from dataclasses import replace
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.request import urlopen
from unittest.mock import patch

from websockets.sync.client import connect
from websockets.exceptions import ConnectionClosed

from server.accounts import Accounts
from server.network import LOCAL
from server.service import Service


ROOT = Path(__file__).resolve().parents[1]


def available_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def eventually(probe, ignored=()):
    end = monotonic() + 15
    while monotonic() < end:
        try:
            if result := probe():
                return result
        except ignored:
            pass
        sleep(.1)
    raise TimeoutError("Timed out waiting for the browser.")


def frame(stream):
    size = bytearray()
    while (byte := stream.read(1)) != b":":
        if not byte:
            raise EOFError("Firefox closed its remote connection.")
        size.extend(byte)
    return json.loads(stream.read(int(size)))


@contextmanager
def driver(engine, executable, profile, extra_args):
    port = available_port()
    with ExitStack() as cleanup:
        if engine == "firefox":
            (profile / "user.js").write_text(f'user_pref("marionette.port", {port});\n', encoding="utf-8")
            args = ["-headless", "-no-remote", "-profile", str(profile), "-marionette"]
        else:
            args = ["--headless", "--no-first-run", "--disable-background-networking", "--no-proxy-server",
                    f"--remote-debugging-port={port}", f"--user-data-dir={profile}", "about:blank"]
        output = cleanup.enter_context((profile.parent / "browser.log").open("wb"))
        proc = subprocess.Popen([str(executable), *args, *extra_args], stdout=output, stderr=subprocess.STDOUT)

        def stop():
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
            print(f"Browser exit: {proc.poll()}",flush=True)

        cleanup.callback(stop)
        serial = 0
        if engine == "firefox":
            client = cleanup.enter_context(eventually(
                lambda: socket.create_connection(("127.0.0.1", port), timeout=.5), (OSError,)))
            client.settimeout(35)
            stream = cleanup.enter_context(client.makefile("rb"))
            frame(stream)

            def command(method, **params):
                nonlocal serial
                serial += 1
                packet = json.dumps([0, serial, method, params]).encode()
                client.sendall(str(len(packet)).encode() + b":" + packet)
                reply = frame(stream)
                if reply[2]:
                    raise RuntimeError(reply[2]["message"])
                return reply[3]

            info=command("WebDriver:NewSession", capabilities={})
            print("Browser ready: Firefox",info.get("capabilities",{}).get("browserVersion","unknown"),flush=True)
            def choose_window(fresh=False):
                handles=[] if fresh else command("WebDriver:GetWindowHandles")
                if not handles:
                    handles=[command("WebDriver:NewWindow",type="tab")["handle"]]
                command("WebDriver:SwitchToWindow",handle=handles[0])
            eventually(lambda:(choose_window(),True)[1],(RuntimeError,))
            first=True
            def navigate(url):
                nonlocal first
                try:
                    command("WebDriver:Navigate",url=url)
                except RuntimeError as error:
                    if not first or not any(word in str(error).lower() for word in ("no such window","browsing context","discarded","window not found")):
                        raise
                    choose_window(fresh=True)
                    command("WebDriver:Navigate",url=url)
                finally:
                    first=False

            def evaluate(expression):
                return command("WebDriver:ExecuteScript", script="return (" + expression + ");",
                               args=[], sandbox=None)["value"]

            yield evaluate, navigate, lambda: eventually(
                lambda: (command("WebDriver:AcceptAlert"), True)[1], (RuntimeError,))
        else:
            def debugger_url():
                with urlopen(f"http://127.0.0.1:{port}/json/list", timeout=.5) as response:
                    return next((tab["webSocketDebuggerUrl"] for tab in json.load(response)
                                 if tab["type"] == "page"), None)

            client = cleanup.enter_context(connect(eventually(debugger_url, (OSError,)), proxy=None, max_size=16 * 1024 * 1024))
            dialog = False

            def command(method, **params):
                nonlocal serial, dialog
                serial += 1
                client.send(json.dumps({"id": serial, "method": method, "params": params}))
                while True:
                    reply = json.loads(client.recv(timeout=15))
                    if reply.get("method") == "Page.javascriptDialogOpening":
                        dialog = True
                    if reply.get("id") == serial:
                        if "error" in reply:
                            raise RuntimeError(reply["error"]["message"])
                        return reply["result"]

            command("Page.enable")
            print("Browser ready: Chromium",command("Browser.getVersion").get("product","unknown"),flush=True)

            def evaluate(expression):
                reply = command("Runtime.evaluate", expression=expression, returnByValue=True, userGesture=True)
                if "exceptionDetails" in reply:
                    raise RuntimeError(reply["exceptionDetails"].get("exception", {}).get("description", "JavaScript error"))
                return reply["result"].get("value")

            def confirm():
                nonlocal dialog
                while not dialog:
                    dialog = json.loads(client.recv(timeout=15)).get("method") == "Page.javascriptDialogOpening"
                command("Page.handleJavaScriptDialog", accept=True)
                dialog = False

            try:
                yield evaluate, lambda url: command("Page.navigate", url=url), confirm, command
            finally:
                with suppress(ConnectionClosed, TimeoutError):
                    command("Browser.close")
                with suppress(subprocess.TimeoutExpired):
                    proc.wait(timeout=8)


class VisualCheck:
    def __init__(self, command, evaluate, output):
        self.command = command
        self.evaluate = evaluate
        self.output = output
        output.mkdir(parents=True, exist_ok=True)
        self.command("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-reduced-motion", "value": "reduce"},
            {"name": "prefers-color-scheme", "value": "light"},
        ])

    def viewport(self, width):
        self.command("Emulation.setDeviceMetricsOverride", width=width, height=800, deviceScaleFactor=1, mobile=False)
        eventually(lambda: self.evaluate(f"innerWidth === {width} && innerHeight === 800"))

    def screenshot(self, name):
        image = b64decode(self.command("Page.captureScreenshot", format="png")["data"], validate=True)
        if image[:8] != b"\x89PNG\r\n\x1a\n":
            raise AssertionError("Chromium returned invalid PNG data.")
        (self.output / (name + ".png")).write_bytes(image)

    def layout(self, selector, *, first_screen=False):
        target = "document.querySelector(" + json.dumps(selector) + ")"
        eventually(lambda: self.evaluate(f"Boolean({target}) && document.fonts.status === 'loaded'"))
        if first_screen:
            self.evaluate("scrollTo(0, 0)")
        else:
            self.evaluate(f"{target}.scrollIntoView({{block: 'center', behavior: 'instant'}})")
        expected = self.evaluate(f"""(() => {{
            const node = {target};
            const rect = node.getBoundingClientRect();
            const top = document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2);
            return {{
                fits: document.documentElement.scrollWidth <= innerWidth + 1,
                visible: rect.width > 0 && rect.height > 0 && rect.top >= -1 && rect.bottom <= innerHeight + 1,
                reachable: Boolean(top && node.contains(top)),
                textFits: node.scrollWidth <= node.clientWidth + 2,
            }};
        }})()""")
        if not all(expected.values()):
            raise AssertionError(f"Visual layout at {self.evaluate('innerWidth')} px for {selector}: {expected}")

    def capture(self, screen, selector, *, first_screen=False):
        for width in (360, 768, 1280):
            name = f"{screen}-{width}"
            try:
                self.viewport(width)
                self.layout(selector, first_screen=first_screen)
                self.screenshot(name)
                header = (self.output / (name + ".png")).read_bytes()[:24]
                if (int.from_bytes(header[16:20], "big"), int.from_bytes(header[20:24], "big")) != (width, 800):
                    raise AssertionError(f"Unexpected image size in {name}.png")
            except Exception:
                with suppress(Exception):
                    self.screenshot(name + "-error")
                raise
        print(f"PASS visual {screen}", flush=True)

    def verify_occlusion(self):
        selector = ".daily-study .primary"
        try:
            self.viewport(360)
            self.layout(selector, first_screen=True)
            self.evaluate("""(() => {
                const rect = document.querySelector(".daily-study .primary").getBoundingClientRect();
                const cover = document.createElement("div");
                cover.id = "visual-test-cover";
                Object.assign(cover.style, { position: "fixed", zIndex: "99999",
                    left: rect.left + "px", top: rect.top + "px",
                    width: rect.width + "px", height: rect.height + "px" });
                document.body.append(cover);
            })()""")
            try:
                self.layout(selector, first_screen=True)
            except AssertionError as error:
                if "'reachable': False" not in str(error):
                    raise
            else:
                raise AssertionError("The visual check missed a deliberately covered action.")
        finally:
            self.evaluate("document.getElementById('visual-test-cover')?.remove()")
            self.viewport(1280)

    def enlarged_menu(self):
        self.viewport(360)
        try:
            self.evaluate("document.documentElement.style.fontSize = '200%'")
            self.layout(".mobile-nav button:last-child")
            self.evaluate("document.querySelector('.mobile-nav button:last-child').click()")
            self.layout("dialog.drawer[open] [data-dialog-focus]")
        except Exception:
            with suppress(Exception):
                self.screenshot("enlarged-menu-error")
            raise
        finally:
            self.evaluate("document.querySelector('dialog.drawer[open]')?.close(); document.documentElement.style.fontSize = '100%'")
            self.viewport(1280)

    def dark_board(self, selector):
        try:
            self.viewport(360)
            self.evaluate("document.documentElement.dataset.theme = 'dark'; document.documentElement.dataset.motion = 'true'")
            self.layout(selector)
        except Exception:
            with suppress(Exception):
                self.screenshot("dark-board-error")
            raise
        finally:
            self.evaluate("document.documentElement.dataset.theme = 'light'; document.documentElement.dataset.motion = 'true'")
            self.viewport(1280)


def journey(origin, browser, visual_dir=None, smoke=False, workshop=False, area=None, store=None):
    evaluate, navigate, confirm, *protocol = browser
    visuals = VisualCheck(protocol[0], evaluate, visual_dir) if visual_dir else None

    def wait(expression):
        try:
            return eventually(lambda: evaluate(expression))
        except TimeoutError as error:
            screen = evaluate("location.pathname + ' ' + (document.body?.innerText ?? '').slice(0, 1100)")
            raise AssertionError(f"{expression}\n{screen}") from error

    def dom(selector):
        return "document.querySelector(" + json.dumps(selector) + ")"

    def fill(selector, value):
        element = dom(selector)
        wait("!!" + element)
        evaluate(f"""(() => {{
            const field = {element};
            const value = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field), "value");
            value.set.call(field, {json.dumps(value)});
            field.dispatchEvent(new Event(field.tagName === "SELECT" ? "change" : "input", {{ bubbles: true }}));
        }})()""")

    def click(text, scope="main", tags="button, a, summary", *, dialog=False):
        button = f"""Array.from({dom(scope)}?.querySelectorAll({json.dumps(tags)}) ?? [])
            .find(item => item.offsetWidth && !item.matches(":disabled") && item.textContent.trim() === {json.dumps(text)})"""
        activate = "setTimeout(() => target.click(), 0)" if dialog else "target.click()"
        wait(f"(() => {{ const target = ({button}); if (!target) return false; {activate}; return true; }})()")
        if dialog:
            confirm()

    def page(path):
        navigate(origin + path)
        wait(f"location.pathname === {json.dumps(path.split('?')[0])}")

    def text_present(value):
        wait(f"document.body?.innerText.includes({json.dumps(value)})")

    def answer():
        return wait(r"""(() => {
            const prompt = document.querySelector("main")?.innerText.match(/\b(Term|Definition) (\d+)\b/);
            return prompt && (prompt[1] === "Term" ? "Definition " : "Term ") + prompt[2];
        })()""")

    page("/")
    if visuals: visuals.capture("portal-login", "#account-login button[value=login]")
    click("Rejestracja")
    if visuals: visuals.capture("portal-register", "#account-login button[value=register]")
    fill("#account-login input[name=name]", "Learning browser test")
    fill("#account-login input[name=password]", "local test password only")
    click("Utwórz konto")
    wait("!!document.querySelector('.create-button')")
    if workshop:
        page("/workshop")
        click("Rozpocznij warsztat")
        wait("location.pathname.startsWith('/workshop/')")
        fill(".workshop-grid textarea", "Polska | Warszawa")
        click("Rozpoznaj pary")
        click("Dodaj propozycję")
        wait("!!document.querySelector('.workshop-grid fieldset:nth-child(2) textarea')")
        evaluate("""(() => {
            const field = [...document.querySelectorAll('.workshop-grid select')].find(x=>[...x.options].some(o=>o.value==='include'));
            const setter=Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype,'value').set;
            setter.call(field,'include');field.dispatchEvent(new Event('change',{bubbles:true}));
        })()""")
        click("Sprawdź szkic")
        click("Utwórz zestaw")
        text_present("Zapisano zestaw")
        click("Otwórz zestaw")
        text_present("Polska")
        print("PASS workshop: note → local parser → draft → review → publish",flush=True)
        return

    if visuals:
        evaluate("document.documentElement.dataset.theme = 'light'; document.documentElement.dataset.motion = 'true'")
        wait("document.documentElement.lang === 'pl'")
        visuals.capture("home", ".daily-study .primary", first_screen=True)
        visuals.verify_occlusion()
        if not smoke: visuals.enlarged_menu()
        click("Wklej fiszki")
        fill("dialog[open] input", "Zestaw próbny")
        fill("dialog[open] textarea", "Pojęcie | Definicja")
        if not smoke:
            evaluate("""(() => { const original=window.fetch; window.__originalPreviewFetch=original;
                window.__previewCount=0; window.fetch=(...args)=>String(args[0]).includes('editor/import-text/preview')?
                 (window.__previewCount++,new Promise(resolve=>setTimeout(resolve,800)).then(()=>original.apply(window,args))):original.apply(window,args); })()""")
        click("Podgląd", "dialog[open]")
        if not smoke:
            wait("!!document.querySelector('dialog[open] button[aria-busy=true] .busy-indicator[data-visible=true]')")
        text_present("Liczba fiszek: 1")
        if not smoke:
            wait("window.__previewCount===1")
            evaluate("window.fetch=window.__originalPreviewFetch; delete window.__originalPreviewFetch")
        wait("document.querySelectorAll('dialog[open] .import-sample li').length===1")
        visuals.capture("import", "dialog[open] button.primary")
        if not smoke: visuals.capture("import-pair", "dialog[open] .import-sample li")
        click("Anuluj", "dialog[open]")
    evaluate("document.querySelector('.create-button').click()")
    fill("dialog[open] input[name=title]", "Browser deck")
    click("Utwórz zestaw", "dialog[open]")
    click("Dodaj fiszkę")
    click("Importuj karty")
    size = 121 if area == "V" else 3 if smoke else 49
    fill("textarea[name=paste]", "\n".join(f"Term {i}\tDefinition {i}" for i in range(1, size + 1)))
    click("Sprawdź i pokaż podgląd")
    click("Dodaj do szkicu")
    click("Zapisz teraz")
    text_present("Zapisano na serwerze.")
    wait("document.querySelectorAll('.editor-card').length === "+str(3 if smoke else 24))
    deck = evaluate("location.pathname.split('/').pop()")
    if visuals and not smoke:
        evaluate("document.querySelector('.editor-card textarea').focus()")
        wait("!!document.querySelector('.editor-card:focus-within')")
        visuals.capture("editor-active-row", ".editor-card:focus-within textarea")
    print("PASS registration and saved import", flush=True)

    if area == "Y":
        from server.catalog import Catalog
        from server.editor import Editor
        from tests.image_recall_fixture import command, seed_map

        [account] = store.initialized_accounts()
        library = store.library(account)
        card, digest, regions = seed_map(library, deck)
        setup = "/image-recall?card=" + card + "&side=front"
        page("/material/" + deck + "?answer=back")
        wait("!!document.querySelector('.set-inspector')")
        click("Ucz się z obrazu", ".set-inspector")
        wait("location.pathname === '/image-recall'")
        text_present("Dostępne pytania · 12")
        click("Rozpocznij rundę")
        wait("location.pathname.startsWith('/image-recall/')")
        round_path = evaluate("location.pathname")
        wait("document.querySelectorAll('.region-canvas [data-region] [fill=\"#152038\"]').length === 12")
        assert "Żółty park" not in evaluate("document.querySelector('main').innerText")
        # Drop the response after the real request reaches the server.
        evaluate("""(() => { window.originalFetch = window.fetch;
            window.fetch = (...args) => window.originalFetch(...args).then(response => {
                if (String(args[0]).endsWith('/answer')) {
                    window.fetch = window.originalFetch;
                    throw TypeError('Simulated lost response');
                }
                return response;
            }); })()""")
        click("Nie pamiętam")
        text_present("Oczekiwanie na zapis")
        click("Ponów zapis")
        text_present("Brak trafienia")
        text_present("Pierwsze próby 0/1")
        page(round_path)
        text_present("Brak trafienia")
        text_present("Pierwsze próby 0/1")
        click("Zakończ rundę")
        click("Zakończ rundę", "dialog[open]")
        text_present("Wynik rundy")
        text_present("Powtórz miejsca · 1")

        page(setup + "&mode=locate")
        text_present("Dostępne pytania · 12")
        click("Rozpocznij rundę")
        text_present("Gdzie jest")
        click("Podpowiedź")
        wait("document.querySelectorAll('.recall-player form .recall-region-list button').length === 2")
        wait("""[...document.querySelectorAll('.recall-player form button')].some(
            item => item.textContent === 'Nie pamiętam' && !item.disabled)""")
        evaluate("document.querySelector('.recall-player form .recall-region-list button').click()")
        click("Zatwierdź")
        text_present("Właściwe miejsce")
        click("Zakończ rundę")
        click("Zakończ rundę", "dialog[open]")
        text_present("Wynik rundy")

        page(setup + "&mode=description")
        text_present("Dostępne pytania · 12")
        click("Rozpocznij rundę")
        text_present("Obiekt testowy z numerem")
        assert not evaluate("!!document.querySelector('.recall-player svg.region-canvas')")
        heading = evaluate("document.querySelector('.recall-player h2').textContent")
        region = next(item for item in regions if item["definition"] == heading)
        fill(".recall-answer input", region["label"])
        click("Zatwierdź")
        text_present("Pierwsze próby 1/1")
        click("Zakończ rundę")
        click("Zakończ rundę", "dialog[open]")
        text_present("Wynik rundy")

        edit_path = "/edit/" + deck + "#card-" + card + "-front-region-" + regions[0]["id"]
        navigate(origin + edit_path)
        handle = ".recall-editor-map .recall-handle"
        wait(f'!!document.querySelector("{handle}")')
        click("Zobacz oczami ucznia", ".recall-editor")
        wait("document.querySelectorAll('.recall-editor-map [data-region] [fill=\"#152038\"]').length === 12")
        click("Zobacz oczami ucznia", ".recall-editor")
        first_x = evaluate(f'document.querySelector("{handle}").getAttribute("cx")')
        evaluate(f"""document.querySelector("{handle}").dispatchEvent(
            new KeyboardEvent('keydown', {{ key: 'ArrowRight', shiftKey: true, bubbles: true }}))""")
        wait(f'Math.abs(Number(document.querySelector("{handle}").getAttribute("cx")) - {first_x} - 10) < 0.00001')
        click("Cofnij", ".recall-editor")
        wait(f'document.querySelector("{handle}").getAttribute("cx") === {json.dumps(first_x)}')
        click("Ponów", ".recall-editor")
        click("Zapisz teraz")
        text_present("Zapisano na serwerze.")
        editor = Editor(library)
        saved = editor.read(deck)["rows"][0]["options"]["media"]["front"]
        assert saved["image"] == digest
        assert abs(saved["regions"][0]["points"][0][0] - regions[0]["points"][0][0] - 10 / 1600) < .000001

        large_deck = Catalog(library).create("fixture", command(library), "Large browser map", "", None)["id"]
        large_card, _, large_regions = seed_map(library, large_deck, count=80, tall=True)
        drag_metrics = {}
        if protocol:
            command_browser = protocol[0]
            command_browser("Emulation.setDeviceMetricsOverride", width=1366, height=1000, deviceScaleFactor=1, mobile=False)
            navigate(origin + "/edit/" + large_deck + "#card-" + large_card + "-front-region-" + large_regions[0]["id"])
            wait(f'!!document.querySelector("{handle}")')
            wait("document.activeElement?.id === 'recall-definition-" + large_regions[0]["id"] + "'")
            before_drag = editor.read(large_deck)["revision"]
            evaluate(f"""(() => {{
                const handle = document.querySelector("{handle}");
                const port = handle.closest('.recall-editor-map');
                port.scrollTo(0, 0);
                port.scrollIntoView({{block: 'center', inline: 'center', behavior: 'instant'}});
                const svg = handle.ownerSVGElement;
                const p = new DOMPoint(handle.cx.baseVal.value, handle.cy.baseVal.value).matrixTransform(handle.getScreenCTM());
                // Feed four pointer moves per animation frame and count rendered
                // previews independently of the remote protocol's round-trip time.
                svg.setPointerCapture = () => {{}};
                const pointer = (kind, offset, deltaY) => svg.dispatchEvent(new PointerEvent(kind, {{
                    pointerId: 7, isPrimary: true, pointerType: 'mouse', bubbles: true,
                    button: 0, buttons: kind === 'pointerup' ? 0 : 1, clientX: p.x + offset, clientY: p.y + deltaY
                }}));
                window.dragPreviews = 0;
                new MutationObserver(() => {{ window.dragPreviews++; }})
                    .observe(handle, {{attributes: true, attributeFilter: ['cx']}});
                window.dragEnd = () => pointer('pointerup', 24, 12);
                pointer('pointerdown', 0, 0);
                const batch = start => requestAnimationFrame(() => {{
                    for (let offset = start; offset < start + 4; offset++) pointer('pointermove', offset, 12);
                    if (start < 21) batch(start + 4);
                    else requestAnimationFrame(() => requestAnimationFrame(() => {{ window.dragReady = true; }}));
                }});
                batch(1);
            }})()""")
            wait("window.dragReady")
            previews = evaluate("window.dragPreviews")
            assert 0 < previews <= 6, previews
            assert editor.read(large_deck)["revision"] == before_drag
            evaluate("window.dragEnd()")
            eventually(lambda: editor.read(large_deck)["revision"] == before_drag + 1)
            drag_metrics = {"drag_pointer_moves": 24, "drag_preview_updates": previews, "drag_saves": 1}
        page("/image-recall?card=" + large_card + "&side=front&mode=locate")
        text_present("Dostępne pytania · 80")
        click("Rozpocznij rundę")
        wait("document.querySelectorAll('.region-canvas [data-region]').length === 80")
        if protocol and visuals is not None:
            visuals.capture("image-recall-large", ".recall-player form .primary")
        if protocol:
            command_browser = protocol[0]
            for width in (320, 390, 768, 1366):
                command_browser("Emulation.setDeviceMetricsOverride", width=width, height=800, deviceScaleFactor=1, mobile=False)
                wait(f"innerWidth==={width} && document.documentElement.scrollWidth<={width}")
            evaluate("""window.regionLatency = []; window.regionTouchStart = 0;
                const map = document.querySelector('.recall-player-map');
                map.addEventListener('pointerdown', () => { window.regionTouchStart = performance.now(); }, true);
                const choices = document.querySelector('.recall-player form .recall-region-list');
                new MutationObserver(() => {
                    if (window.regionTouchStart && choices.querySelector('[aria-pressed=true]')) {
                        window.regionLatency.push(performance.now() - window.regionTouchStart);
                        window.regionTouchStart = 0;
                    }
                }).observe(choices, {subtree: true, attributes: true, attributeFilter: ['aria-pressed']});""")
            for index in range(20):
                for _ in range(20):
                    target = evaluate(f"""(() => {{
                        const i = {index}; const svg = document.querySelector('.region-canvas');
                        const item = svg.querySelectorAll('[data-region]')[i].querySelector('rect,polygon');
                        const box = item.getBBox();
                        const point = new DOMPoint(box.x + box.width / 2, box.y + box.height * .25).matrixTransform(item.getScreenCTM());
                        return [Math.round(point.x), Math.round(point.y)];
                    }})()""")
                    if 0 < target[1] < 800:
                        break
                    evaluate("document.querySelector('.recall-player-map').scrollBy(0, 100)")
                x, y = target
                command_browser("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": x, "y": y}])
                command_browser("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
                wait(f"window.regionLatency.length === {index + 1}")
            values = sorted(evaluate("window.regionLatency"))
            print("Y_METRICS " + json.dumps({"regions": 80, "samples": len(values),
                  "touch_to_selection_p95_ms": round(values[18], 2), "browser": "chromium",
                  "touch": "emulated", "viewport": [1366, 800]} | drag_metrics), flush=True)
            assert values[18] < 100
        assert library.media_path(digest).is_file()
        print("PASS image recall: three modes, lost response, refresh, result and 80 regions", flush=True)
        return

    if area == "X":
        from datetime import timedelta
        from uuid import uuid4
        from server.database import database
        from server.goals import Goals
        from server.progress import ProgressReport
        from server.study_capacity import StudyCapacity

        [account] = store.initialized_accounts()
        library = store.library(account)
        capacity = StudyCapacity(library)
        goals = Goals(library)

        def command(revision=0):
            return {"operation_id": str(uuid4()), "installation_id": library.installation_id,
                    "base_revision": revision}

        with database(library.path) as db:
            today = capacity.clock().astimezone(ProgressReport.timezone(db)).date()
        for days, title in ((3, "Geografia"), (5, "Historia")):
            goals.save(account, command(), None, {"title": title, "filters": {"set_id": deck},
                "direction": "back", "deadline": (today + timedelta(days=days)).isoformat(),
                "weekdays": list(range(7)), "days_off": [], "minutes": 10, "reminder": False})
        page("/progress?tab=plan")
        click("Połącz plany")
        fill(".capacity-calendar-settings input[type=date]", (today + timedelta(days=1)).isoformat())
        click("Dodaj ten zakres do podglądu")
        click("Sprawdź podgląd", ".capacity-profile")
        text_present("Wpływ na plan")
        assert capacity.profile()["revision"] == 0
        click("Potwierdź i zapisz", ".capacity-profile")
        text_present("Mój tydzień")
        assert capacity.calendar()["exceptions"][0]["minutes"] == 0

        click("Ustawienia budżetu")
        click("Sprawdź podgląd", ".capacity-profile")
        text_present("Sprawdź budżet przed zapisem")
        settings = capacity.profile()
        updated = [20] * 7
        preview = capacity.preview(settings["revision"], True, updated)
        capacity.save(account, command(settings["revision"]), True, updated, preview["token"])
        click("Potwierdź i zapisz", ".capacity-profile")
        text_present("Budżet nauki się zmienił.")
        click("Sprawdź podgląd", ".capacity-profile")
        click("Anuluj", ".capacity-profile")
        if protocol:
            for width in (320, 768, 1366):
                protocol[0]("Emulation.setDeviceMetricsOverride", width=width, height=800, deviceScaleFactor=1, mobile=False)
                wait(f"innerWidth==={width} && document.documentElement.scrollWidth<={width}")
        click("Rozpocznij blok", ".capacity-week")
        wait("location.pathname.startsWith('/learn/')")
        with database(library.path) as db:
            row = db.execute("SELECT snapshot_json FROM session WHERE status='active'").fetchone()
            assert json.loads(row[0])["lesson"]["scope"]["kind"] == "capacity"
        print("PASS capacity: overlapping goals, date exception, preview conflict, and confirmed lesson", flush=True)
        return

    if area == "W":
        from datetime import timedelta
        from server.database import database
        from server.review_scheduler import utc_now

        page("/material/"+deck+"?answer=back")
        wait("document.querySelectorAll('.set-rows li').length===40")
        for index in (1, 2):
            evaluate(f"document.querySelector('.set-rows li:nth-child({index}) input').click()")
        click("Porównaj te dwie")
        click("Sprawdź parę")
        text_present("Definition 1")
        text_present("Definition 2")
        for width, height in ((320, 640), (390, 844), (768, 1024), (1366, 768)) if protocol else ():
            protocol[0]("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=False)
            wait(f"innerWidth==={width} && document.documentElement.scrollWidth<={width} && "
                 "document.querySelectorAll('.contrast-comparison .contrast-card').length===2")
        click("Otwórz parę")
        text_present("Porównanie fiszek")
        click("Otwórz wskazówkę pamięciową")
        fill(".contrast-note textarea", "Skojarzenie testowe")
        click("Zapisz wskazówkę")
        text_present("Zapisano.")
        click("Sprawdź później")
        text_present("Samodzielna próba od")
        wait("!document.querySelector('main').innerText.includes('Definition 1')")
        assert evaluate("!document.querySelector('main').innerText.includes('Skojarzenie testowe')")
        [account] = store.initialized_accounts()
        library = store.library(account)
        with database(library.path, write=True) as db:
            at = utc_now()
            db.execute("UPDATE contrast_checkpoint SET armed_at=?,eligible_at=?",
                       ((at-timedelta(days=1)).isoformat(), (at-timedelta(seconds=1)).isoformat()))
        page("/progress/contrast?tab=due")
        click("Sprawdź bez podpowiedzi", ".contrast-recommendation")
        click("Sprawdź bez podpowiedzi", ".contrast-panel")
        text_present("Pytanie 1/2")
        evaluate("""(() => {
            const original = window.fetch;
            window.fetch = async (...args) => {
              const response = await original(...args);
              if (String(args[0]).endsWith('/answer')) {
                window.fetch = original;
                window.receipt = await response.clone().json();
                throw new TypeError('Simulated lost reply');
              }
              return response;
            };
        })()""")
        fill(".contrast-panel form input", answer())
        click("Zatwierdź odpowiedź")
        text_present("Potwierdzenie nie dotarło.")
        assert evaluate("JSON.stringify(window.receipt)==='{\"received\":true,\"closed\":false}'")
        with database(library.path) as db:
            assert db.execute("SELECT count(*) FROM attempt").fetchone()[0] == 0
        click("Sprawdź i ponów")
        text_present("Pytanie 2/2")
        assert evaluate("""!Array.from(document.querySelectorAll('main, main [aria-label], main [title]')).some(node =>
          ['Definition 1','Definition 2','Skojarzenie testowe'].some(value =>
            node.innerText?.includes(value) || node.getAttribute('aria-label')?.includes(value) || node.title?.includes(value)))""")
        wait("!!document.querySelector('.contrast-panel form input:enabled')")
        fill(".contrast-panel form input", answer())
        click("Zatwierdź odpowiedź")
        text_present("2/2 · Rozróżniam")
        click("Pokaż wskazówkę")
        text_present("Skojarzenie testowe")
        with database(library.path) as db:
            assert db.execute("SELECT count(*) FROM attempt").fetchone()[0] == 2
        pair = evaluate("new URLSearchParams(location.search).get('pair')")
        assert pair
        with database(library.path, write=True) as db:
            db.execute("""UPDATE card SET knowledge_revision=knowledge_revision+1,revision=revision+1,front=front||' bis'
                WHERE id=(SELECT a_id FROM contrast_pair WHERE id=?)""", (pair,))
        page("/progress/contrast?pair="+pair)
        text_present("Wymaga przeglądu")
        click("Pokaż wskazówkę")
        click("Skopiuj do nowej pary", dialog=True)
        wait("document.querySelectorAll('.contrast-panel .contrast-list input').length>=2")
        for index in (0, 1):
            evaluate(f"document.querySelectorAll('.contrast-panel .contrast-list input')[{index}].click()")
        click("Sprawdź parę")
        click("Otwórz parę")
        click("Otwórz skopiowaną wskazówkę")
        wait("document.querySelector('.contrast-note textarea')?.value==='Skojarzenie testowe'")
        with database(library.path) as db:
            assert db.execute("SELECT count(*) FROM contrast_note").fetchone()[0] == 1
        click("Zapisz wskazówkę")
        text_present("Zapisano.")
        print('W_METRICS {"manual_pairs":2,"confirmed_pairs":1,"graded_attempts":2}', flush=True)
        print("PASS contrast: set selection, note, delayed check, lost receipt replay, two graded answers", flush=True)
        return

    if area == "V":
        page("/material/"+deck+"?answer=back")
        wait("document.querySelectorAll('.set-rows li').length===40 && !!document.querySelector('.set-inspector .flashcard')")
        assert evaluate(r"""performance.getEntriesByType('resource').filter(entry =>
          entry.name.includes('/api/v1/catalog/set/') && /\/(overview|rows|cards\/[^/]+)$/.test(entry.name)).length""") <= 3
        evaluate("document.querySelector('.set-rows li:nth-child(40) .set-row-open').click()")
        wait("document.querySelector('.set-inspector h2')?.textContent.endsWith('40')")
        click("Następna", ".set-inspector")
        wait("document.querySelector('.set-inspector h2')?.textContent.endsWith('41')")
        click("Poprzednia", ".set-inspector")
        wait("document.querySelector('.set-inspector h2')?.textContent.endsWith('40')")
        evaluate("(() => {const back=document.querySelector('.set-back-list');if(back?.offsetWidth)back.click();})()")
        evaluate("document.querySelector('.set-rows li:nth-child(38) input').click()")
        click("Następna", ".set-pagination")
        wait("document.querySelector('.set-row-number')?.textContent==='41'")
        click("Następna", ".set-pagination")
        wait("document.querySelector('.set-row-number')?.textContent==='81'")
        evaluate("document.querySelector('.set-rows li:nth-child(4) input').dispatchEvent(new MouseEvent('click',{bubbles:true,shiftKey:true}))")
        text_present("Wybrane fiszki: 47")
        evaluate("""(() => {window.areaVFetch=window.fetch; window.fetch=async (url,options)=>{
          if(String(url).endsWith('/rows')&&JSON.parse(options?.body||'{}').q==='Definition 38'){
            window.areaVStaleStarted=true;
            const response=await window.areaVFetch(url,{...options,signal:undefined});
            await new Promise(resolve=>setTimeout(resolve,850));window.areaVStaleDone=true;return response;
          }
          return window.areaVFetch(url,options);
        };})()""")
        fill(".set-search input[type=search]", "Definition 38")
        evaluate("document.querySelector('.set-search').requestSubmit()")
        wait("window.areaVStaleStarted===true")
        fill(".set-search input[type=search]", "Definition 84")
        evaluate("document.querySelector('.set-search').requestSubmit()")
        wait("document.querySelector('.set-row-number')?.textContent==='84'")
        text_present("Poza filtrem: 46")
        wait("window.areaVStaleDone===true")
        assert evaluate("document.querySelector('.set-row-number')?.textContent==='84'")
        evaluate("window.fetch=window.areaVFetch")
        click("Sprawdź się tutaj")
        text_present("Trafienie po drugiej stronie")
        assert evaluate("""!document.querySelector('.set-rows')?.textContent.includes('Definition 84') &&
          !document.querySelector('.set-inspector')?.textContent.includes('Definition 84')""")
        for _ in range(3):
            click("Odsłoń", ".set-rows")
            text_present("Definition 84")
            click("Ukryj", ".set-rows")
        text_present("Odsłonięte fiszki: 1")
        click("Pokaż zaznaczone")
        wait("document.querySelector('.set-row-number')?.textContent==='38'")
        assert evaluate("document.querySelectorAll('.set-rows li').length===40")
        click("Wróć do wyników")
        click("Wyczyść", ".set-search")
        click("Zaznacz wszystkie wyniki (121)")
        text_present("Wybrane fiszki: 121")
        click("Ćwicz wybrane")
        wait("document.querySelectorAll('.set-batches select option').length===2")
        evaluate("document.querySelector('.set-batches input[value=lesson]').click()")
        wait("document.querySelectorAll('.set-batches select option').length===3")
        evaluate("document.querySelector('.set-batches input[value=browse]').click()")
        fill(".set-batches select", "1")
        click("Przeglądaj wybrane", ".set-batches")
        wait("location.pathname.startsWith('/study/')")
        text_present("Sesja fiszek")
        click("Wróć do zestawu")
        text_present("Wybrane fiszki: 121")
        wait("document.querySelector('.set-batches select option:nth-child(2)')?.textContent.includes('Otwarto')")
        click("Dodaj gwiazdki")
        text_present("Fiszki do zmiany: 121")
        evaluate("""(() => {window.areaVStarFetch=window.fetch;window.areaVStarOps=[];window.fetch=async (url,options)=>{
          if(!String(url).endsWith('/stars'))return window.areaVStarFetch(url,options);
          const body=JSON.parse(options.body);window.areaVStarOps.push(body.operation_id);
          const response=await window.areaVStarFetch(url,options);
          if(window.areaVStarOps.length===2)throw new TypeError('Simulated lost acknowledgement');
          return response;
        };})()""")
        click("Zapisz gwiazdki", ".set-star-changes")
        text_present("Zapisano 100 z 121 zmian")
        click("Sprawdź i ponów", ".set-star-changes")
        text_present("Zapisano 121 z 121 zmian")
        assert evaluate("window.areaVStarOps[1]===window.areaVStarOps[2]")
        click("Cofnij", ".set-star-changes")
        click("Potwierdź cofnięcie", ".set-star-changes")
        text_present("Cofnięto 121 z 121 zmian")
        evaluate("window.fetch=window.areaVStarFetch")
        click("Zamknij", ".set-star-changes")
        click("Edytuj fiszkę", ".set-inspector-slot")
        wait("location.pathname.startsWith('/edit/')&&location.hash.startsWith('#card-')")
        click("← Wróć do zestawu")
        text_present("Wybrane fiszki: 121")
        from statistics import quantiles
        from tests.area_v_benchmark import fixture
        [account] = store.initialized_accounts()
        large, keys = fixture(store.library(account))
        page("/material/"+large+"?answer=back")
        wait("document.querySelectorAll('.set-rows li').length===40 && !!document.querySelector('.set-inspector .flashcard')")
        cold = evaluate("performance.now()")
        warm = []
        for index in range(20):
            expected = 41 if index % 2 == 0 else 1
            evaluate(f"""(() => {{
              const target={expected}, start=performance.now();
              window.areaVLatency=null;
              let observer=new MutationObserver(()=>{{
                if(Number(document.querySelector('.set-row-number')?.textContent)===target){{
                  window.areaVLatency=performance.now()-start;observer.disconnect();
                }}
              }});
              observer.observe(document.querySelector('main'),{{childList:true,subtree:true}});
              const buttons=document.querySelectorAll('.set-pagination > button');
              buttons[{1 if expected==41 else 0}].click();
            }})()""")
            warm.append(wait("window.areaVLatency"))
            assert evaluate("document.querySelectorAll('.set-rows li').length===40")
        page("/material/"+large+"?answer=back#card-"+keys[4986])
        wait("document.querySelector('.set-inspector h2')?.textContent.endsWith('4987')")
        jump = evaluate("performance.now()")
        assert evaluate("""document.querySelectorAll('.set-inspector a[href^="/documents/"]').length===1""")
        click("Edytuj fiszkę", ".set-inspector-slot")
        wait("location.pathname.startsWith('/edit/')&&!!document.querySelector('.editor-card textarea')")
        evaluate("window.areaVReturn=performance.now()")
        click("← Wróć do zestawu")
        wait("document.querySelector('.set-inspector h2')?.textContent.endsWith('4987')")
        returned = evaluate("performance.now()-window.areaVReturn")
        fill(".set-search input[type=search]", "lodz")
        evaluate("(() => {window.areaVSearch=performance.now();document.querySelector('.set-search').requestSubmit();})()")
        wait("!!document.querySelector('.set-list-heading [role=status]')?.textContent.startsWith('50 ')")
        search_ms = evaluate("performance.now()-window.areaVSearch")
        if protocol:
            for width,height in ((320,640),(390,844),(768,1024),(1366,768)):
                protocol[0]("Emulation.setDeviceMetricsOverride",width=width,height=height,deviceScaleFactor=1,mobile=False)
                wait(f"innerWidth==={width}")
                assert evaluate("document.querySelectorAll('.set-inspector').length===1 && document.documentElement.scrollWidth<=innerWidth+1")
        print("V_METRICS "+json.dumps({"layer":"browser via local HTTP","cards":5000,"initial_ms":round(cold,2),
              "anchor_4987_ms":round(jump,2),"return_from_editor_ms":round(returned,2),"search_ms":round(search_ms,2),
              "warm_p95_ms":round(quantiles(warm,n=20,method="inclusive")[-1],2)}),flush=True)
        print("PASS set reader: bounded pages, range selection, stale search and hidden answers", flush=True)
        print("PASS set batches, lost star response replay, undo and return from editor", flush=True)
        return

    page("/learn?tab=lesson&set="+deck+"&minutes=5")
    text_present("Twój plan")
    wait("!![...document.querySelectorAll('main button')].find(b=>b.textContent.trim()==='Zacznij'&&!b.disabled)")
    if visuals:visuals.capture("lesson-plan", "main button.primary")
    click("Zacznij")
    wait("location.pathname.startsWith('/learn/')")
    text_present("Dlaczego to pytanie?")
    click("Zakończ lekcję",dialog=True)
    text_present("Wynik lekcji")
    print("PASS lesson preview, start and result", flush=True)

    if smoke:
        page("/material/"+deck)
        text_present("Browser deck")
        if visuals: visuals.capture("set", "main .form-actions a.primary")
        page("/flashcards?set="+deck+"&answer=front")
        fill('main select:has(option[value="front"])', "back")
        wait("location.search.includes('answer=back')")
        click("Przeglądanie")
        wait("document.querySelector('.flashcard-player')?.dataset.side === 'front'")
        evaluate("document.querySelector('.flashcard-player').click()")
        wait("document.querySelector('.flashcard-player')?.dataset.side === 'back'")
        page("/learn?set="+deck)
        fill("main form select","write")
        click("Rozpocznij")
        fill("main textarea",answer())
        click("Sprawdź odpowiedź")
        text_present("Poprawna odpowiedź")
        page("/exam?set="+deck)
        fill("main fieldset.learning-options input[type=number]","1")
        evaluate("""(() => {
            for (const label of document.querySelectorAll(".exam-types label")) {
                const box=label.querySelector("input");
                if(box.checked!==(label.textContent.trim()==="Pisemne"))box.click();
            }
        })()""")
        click("Przygotuj arkusz")
        click("Rozpocznij test")
        if visuals:visuals.capture("exam",".exam-screen textarea")
        fill(".exam-screen textarea",answer())
        text_present("Odpowiedź zapisana")
        click("Oddaj test")
        text_present("Sprawdź przed oddaniem")
        click("Potwierdź oddanie")
        text_present("Wynik testu")
        wait("document.querySelector('.exam-score')?.textContent.includes('1/1')")
        page("/progress?tab=mistakes")
        wait("!!document.querySelector('#page-title')")
        if visuals:visuals.capture("mistakes","main .study-tabs button[aria-pressed=true]")
        page("/")
        wait("!!document.querySelector('.daily-study')")
        page("/settings")
        click("Wyloguj się")
        wait("!!document.querySelector('#account-login button[value=login]:enabled')")
        evaluate("fetch('/api/v1/preferences').then(response => { document.body.dataset.loggedOut = response.status; })")
        wait("document.body.dataset.loggedOut === '401'")
        print("PASS smoke: directions, answer, exam, return and logout",flush=True)
        return

    page("/edit/"+deck)
    fill(".editor-find input", "Term 49")
    wait("document.querySelector('[data-find-hit] textarea')?.value === 'Term 49'")
    click("Edytuj wynik")
    wait("document.activeElement.value === 'Term 49'")
    fill("[data-find-hit] textarea", "Uncommitted marker")
    fill(".editor-find input", "Uncommitted marker")
    wait("document.querySelector('[data-find-hit] textarea')?.value === 'Uncommitted marker'")
    click("Cofnij")
    text_present("Brak trafień")
    print("PASS search across the editor draft", flush=True)

    page("/library?q=Browser&language=pl&kind=set&sort=title")
    wait("document.querySelectorAll('.catalog-filter-chips [data-filter]').length === 2")
    click("Wyczyść filtry")
    wait("location.search.includes('q=Browser') && location.search.includes('sort=title') && !location.search.includes('language=') && !location.search.includes('kind=')")
    if visuals:
        wait("!!document.querySelector('.catalog-row .set-cover')")
        visuals.capture("catalog", ".catalog-row .set-link")
    evaluate("history.back()")
    wait("document.querySelectorAll('.catalog-filter-chips [data-filter]').length === 2")
    print("PASS filters retain search and restore from history", flush=True)

    page("/flashcards?set=" + deck + "&answer=back")
    click("Przeglądanie")
    wait("!!document.querySelector('.flashcard-player .card-face[data-layout]')")
    flashcards = evaluate("location.pathname")
    if visuals:
        visuals.capture("flashcard", ".flashcard-player")
    wait("document.querySelector('.flashcard-player').dataset.side === 'front'")
    evaluate("document.querySelector('.flashcard-player').click()")
    wait("document.querySelector('.flashcard-player').dataset.side === 'back'")
    click("Skupienie")
    wait("document.documentElement.dataset.studyFocus === 'true' && document.activeElement.textContent.trim() === 'Zakończ skupienie'")
    evaluate("""document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape', bubbles:true}))""")
    wait("document.documentElement.dataset.studyFocus === 'false' && document.activeElement.textContent.trim() === 'Skupienie'")
    click("Popraw fiszkę")
    wait("location.hash.endsWith('-back') && document.activeElement.id === location.hash.slice(6)")
    click("Wróć do sesji")
    wait("location.pathname === " + json.dumps(flashcards))
    print("PASS flashcard focus, edit link and return to session", flush=True)

    page("/learn?set=" + deck)
    fill("main form select", "write")
    click("Rozpocznij")
    fill("main textarea", answer())
    click("Sprawdź odpowiedź")
    text_present("Poprawna odpowiedź")
    print("PASS learning and grading", flush=True)

    page("/exam?set=" + deck)
    fill("main fieldset.learning-options input[type=number]", "1")
    evaluate("""(() => {
        for (const label of document.querySelectorAll(".exam-types label")) {
            const box = label.querySelector("input");
            if (box.checked !== (label.textContent.trim() === "Pisemne")) box.click();
        }
    })()""")
    click("Przygotuj arkusz")
    click("Rozpocznij test")
    fill(".exam-screen textarea", answer())
    text_present("Odpowiedź zapisana")
    click("Oddaj test")
    text_present("Sprawdź przed oddaniem")
    click("Wróć do arkusza")
    wait("!document.getElementById('review-submit-title')?.closest('dialog')?.open")
    click("Oddaj test")
    text_present("Sprawdź przed oddaniem")
    click("Potwierdź oddanie")
    text_present("Wynik testu")
    wait("document.querySelector('.exam-score')?.textContent.includes('1/1')")
    print("PASS exam autosave and score", flush=True)

    page("/games?set=" + deck)
    wait("document.querySelectorAll('.game-types .game-preview').length === 4")
    click("Zagraj")
    wait("document.querySelectorAll('.pair-select').length >= 4")
    evaluate(r"""(() => {
        const buttons = Array.from(document.querySelectorAll(".pair-select"));
        const card = button => button.querySelector(".pair-preview").textContent.match(/\d+/)[0];
        buttons[0].click();
        setTimeout(() => buttons.find(button => button !== buttons[0] && card(button) === card(buttons[0])).click(), 0);
    })()""")
    wait("document.querySelector('.game-pairs')?.previousElementSibling.textContent.includes('Poprawna para')")
    print("PASS game move", flush=True)

    if visuals:
        evaluate(f"""void (async () => {{
            try {{
                const prefs = await fetch('/api/v1/preferences').then(response => response.json());
                const response = await fetch('/api/v1/games', {{
                    method: 'POST',
                    headers: {{'Content-Type': 'application/json', 'X-LernBetter-Context': prefs.session_context}},
                    body: JSON.stringify({{operation_id: crypto.randomUUID(), installation_id: prefs.installation_id,
                        base_revision: 0, settings: {{game: 'gems', set_id: {json.dumps(deck)}, seed: 42, static: true}}}})
                }});
                if (!response.ok) throw new Error('HTTP ' + response.status);
                document.body.dataset.visualGame = (await response.json()).id;
            }} catch (error) {{ document.body.dataset.visualGame = 'error:' + error.message; }}
        }})()""")
        game = wait("document.body.dataset.visualGame")
        if game.startswith("error:"):
            raise AssertionError(game)
        page("/games/" + game)
        wait("document.querySelectorAll('.game-gems [role=gridcell], .game-gems button').length === 64")
        selector = ".game-gems button"
        visuals.capture("gems", selector)
        visuals.dark_board(selector)


    page("/progress?tab=history")
    wait("!!document.querySelector('.calendar-details')")
    wait("""document.querySelectorAll('.calendar-desktop button[tabindex="0"]').length === 1""")
    page("/progress")
    click("Reset danych nauki")
    click("Sprawdź zakres resetu")
    click("Utwórz kopię i zresetuj")
    click("Utwórz kopię i zresetuj","dialog[open]")
    text_present("Zapisano punkt przywracania")
    page("/settings")
    wait("!!document.querySelector('.appearance-preview[data-preview-theme]')")
    text_present("Dźwięki nauki")
    click("Wyloguj się")
    wait("!!document.querySelector('#account-login button[value=login]:enabled')")
    evaluate("""fetch("/api/v1/preferences").then(response => { document.body.dataset.loggedOut = response.status; })""")
    wait("document.body.dataset.loggedOut === '401'")
    navigate("about:blank")
    print("PASS reset, backup and logout", flush=True)


def find_browser(engine):
    names = ("firefox",) if engine == "firefox" else ("google-chrome", "chromium", "chromium-browser", "msedge")
    for name in names:
        if binary := shutil.which(name):
            return Path(binary)
    windows = ("Mozilla Firefox/firefox.exe",) if engine == "firefox" else (
        "Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe")
    for root in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        if folder := os.environ.get(root):
            for name in windows:
                if (binary := Path(folder, name)).is_file():
                    return binary
    return None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine", choices=("chromium", "firefox"))
    parser.add_argument("--smoke",action="store_true")
    parser.add_argument("--workshop",action="store_true")
    parser.add_argument("--area", choices=("V","W","X","Y"))
    parser.add_argument("--executable", type=Path)
    parser.add_argument("--browser-arg", action="append", default=[])
    parser.add_argument("--visual-dir", type=Path, help="Chromium screenshot output from the temporary test account")
    args = parser.parse_args()
    if args.visual_dir and args.engine != "chromium":
        parser.error("--visual-dir requires Chromium.")
    executable = args.executable.resolve() if args.executable else find_browser(args.engine)
    if not executable or not executable.is_file():
        parser.exit(2,f"ENVIRONMENT: {args.engine} is unavailable. Pass --executable to use an installed browser.\n")
    if not (ROOT / "web/dist/index.html").is_file():
        parser.error("Build the web interface before running the browser test.")
    with TemporaryDirectory(prefix="lernbetter-browser-test-", ignore_cleanup_errors=True) as directory:
        root = Path(directory)
        profile = root / "profile"
        profile.mkdir()
        # Chromium headless can reset a transport before Proactor reports its disconnect.
        selector = patch("uvicorn.loops.asyncio.asyncio_loop_factory", return_value=asyncio.SelectorEventLoop)
        with selector if os.name == "nt" and args.engine == "chromium" else nullcontext():
            store = Accounts(root, key=os.urandom(32))
            service = Service(store, replace(LOCAL, port=available_port()))
        try:
            with driver(args.engine, executable, profile, args.browser_arg) as browser:
                try:
                    journey(service.listener.url,browser,args.visual_dir,smoke=args.smoke,workshop=args.workshop,area=args.area,store=store)
                except Exception:
                    if args.visual_dir and args.engine=="chromium":
                        evaluate,_,_,command=browser
                        with suppress(Exception):
                            if evaluate("!!document.querySelector('#page-title') && !document.querySelector('#account-login')"):
                                evaluate("document.querySelectorAll('input[type=password],.recovery-print').forEach(node=>node.remove())")
                                VisualCheck(command,evaluate,args.visual_dir).screenshot("journey-error")
                    raise
        except (TimeoutError, RuntimeError, EOFError):
            log = root / "browser.log"
            if log.exists():
                print(log.read_text(encoding="utf-8", errors="replace")[-3000:], flush=True)
            raise
        finally:
            service.close()
