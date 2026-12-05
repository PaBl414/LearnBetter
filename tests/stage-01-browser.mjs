import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { resolve, join } from "node:path";
import { pathToFileURL } from "node:url";
import { setTimeout as delay } from "node:timers/promises";
import { once } from "node:events";

const executable = process.argv[2];
if (!executable) throw new Error("Pass the Chrome or Chromium executable.");
const profile = await mkdtemp(join(tmpdir(), "lernbetter-chrome-"));
const browser = spawn(executable, [
  "--headless", "--remote-debugging-port=0", "--no-first-run",
  "--disable-background-networking", "--disable-gpu",
  ...process.argv.slice(3), `--user-data-dir=${profile}`, "about:blank"
], { stdio: "ignore" });
const browserExited = once(browser, "exit");
let socket;
try {
  let port;
  for (let attempt = 0; attempt < 100; attempt += 1) {
    try {
      port = (await readFile(join(profile, "DevToolsActivePort"), "utf8")).split("\n")[0];
      break;
    } catch (error) {
      if (error.code !== "ENOENT") throw error;
      await delay(100);
    }
  }
  assert.ok(port, "Chromium did not expose DevTools.");
  const tabs = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  socket = new WebSocket(tabs.find(tab => tab.type === "page").webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    socket.addEventListener("open", resolve, { once: true });
    socket.addEventListener("error", reject, { once: true });
  });

  let nextId = 0;
  const pending = new Map();
  const externalRequests = [];
  const runtimeErrors = [];
  socket.addEventListener("message", event => {
    const message = JSON.parse(event.data);
    if (message.method === "Runtime.exceptionThrown") {
      runtimeErrors.push(message.params.exceptionDetails.text);
    }
    if (message.method === "Network.requestWillBeSent") {
      const url = message.params.request.url;
      if (/^https?:/.test(url)) externalRequests.push(url);
    }
    if (message.id) {
      const { resolve, reject } = pending.get(message.id);
      pending.delete(message.id);
      if (message.error) reject(new Error(message.error.message));
      else resolve(message.result);
    }
  });

  function command(method, params = {}) {
    const id = ++nextId;
    return new Promise((resolve, reject) => {
      const timeout = setTimeout(() => {
        pending.delete(id);
        reject(new Error(`No response from Chromium for ${method}`));
      }, 10000);
      pending.set(id, {
        resolve: value => { clearTimeout(timeout); resolve(value); },
        reject: error => { clearTimeout(timeout); reject(error); }
      });
      socket.send(JSON.stringify({ id, method, params }));
    });
  }

  async function evaluate(expression) {
    const result = await command("Runtime.evaluate", { expression, returnByValue: true });
    if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description);
    return result.result.value;
  }

  async function key(key, code, windowsVirtualKeyCode, modifiers = 0) {
    const text = key === "Enter" ? "\r" : key === " " ? " " : "";
    for (const type of ["keyDown", "keyUp"]) {
      await command("Input.dispatchKeyEvent", {
        type, key, code, modifiers, windowsVirtualKeyCode, text: type === "keyDown" ? text : ""
      });
    }
  }

  await command("Page.enable");
  await command("Page.bringToFront");
  await command("Emulation.setFocusEmulationEnabled", { enabled: true });
  await command("Runtime.enable");
  await command("Network.enable");
  await command("Network.emulateNetworkConditions", {
    offline: true, latency: 0, downloadThroughput: 0, uploadThroughput: 0
  });
  const viewportUrl = pathToFileURL(resolve("prototype/index.html")).href;
  await command("Page.navigate", { url: viewportUrl });
  for (let attempt = 0; attempt < 100; attempt += 1) {
    if (await evaluate("!!document.querySelector('#preview h1')")) break;
    await delay(50);
  }

  const screens = {
    home: "Twoja nauka", library: "Biblioteka", set: "Genetyka · podstawy",
    editor: "Edytuj zestaw", learn: "Ucz się", test: "Test z genetyki", result: "Wynik testu"
  };
  for (const width of [390, 768, 1440]) {
    await command("Emulation.setDeviceMetricsOverride", {
      width, height: 900, deviceScaleFactor: 1, mobile: width === 390
    });
    for (const [screen, expected] of Object.entries(screens)) {
      const layout = await evaluate(`(() => {
        const size = document.querySelector("#width");
        size.value = "${width}";
        size.dispatchEvent(new Event("change"));
        const selection = document.querySelector("#screen");
        selection.value = "${screen}";
        selection.dispatchEvent(new Event("change"));
        const frame = document.querySelector("#viewport");
        return [frame.clientWidth, frame.scrollWidth, frame.querySelector("h1").textContent];
      })()`);
      assert.deepEqual(layout, [width, width, expected], `${screen} at ${width}px`);
    }
  }

  await evaluate(`document.querySelector("#screen").value = "home";
    document.querySelector("#screen").dispatchEvent(new Event("change"));`);
  await evaluate(`document.querySelector(".highlight button").focus()`);
  await key("Enter", "Enter", 13);
  assert.equal(await evaluate("document.activeElement.textContent"), "Ucz się");
  await key("Tab", "Tab", 9);
  assert.equal(await evaluate("document.activeElement.textContent"), "Allel");
  await key("Tab", "Tab", 9, 8);
  assert.equal(await evaluate("document.activeElement.textContent"), "Zestaw");
  await key("Enter", "Enter", 13);
  assert.equal(await evaluate("document.activeElement.textContent"), "Genetyka · podstawy");
  await evaluate(`document.querySelector(".card").focus()`);
  await key(" ", "Space", 32);
  assert.equal(await evaluate("document.querySelector('#card-text').textContent"), "Allel");
  await evaluate(`document.querySelector('[data-action="next"]').click()`);
  assert.equal(await evaluate("document.querySelector('#card-count').textContent"), "2 z 2");
  await evaluate(`document.querySelector('[data-screen="test"]').click();
    document.querySelector('#test-form button').click()`);
  assert.equal(await evaluate("document.querySelector('h1').textContent"), "Test z genetyki");
  for (const [answer, score] of [["  ALLEL  ", "1 z 1 · 100%"], ["gen", "0 z 1 · 0%"]]) {
    await evaluate(`document.querySelector('input[name="answer"]').value = ${JSON.stringify(answer)};
      document.querySelector('#test-form button').click()`);
    assert.equal(await evaluate("document.querySelector('#score').textContent"), score);
    await evaluate(`document.querySelector('main [data-screen="test"]').click()`);
  }
  await evaluate(`document.querySelector('[data-screen="library"]').click();
    const filter = document.querySelector("#filter");
    filter.value = "historia";
    filter.dispatchEvent(new Event("input", { bubbles: true }));`);
  assert.equal(await evaluate("document.querySelector('#library-entry').hidden"), true);
  assert.equal(await evaluate("document.querySelector('#library-empty').hidden"), false);
  assert.deepEqual(externalRequests, []);
  assert.deepEqual(runtimeErrors, []);
  console.log("21 layouts passed. Keyboard, flashcards, filtering, scoring and offline file load passed.");
} finally {
  socket?.close();
  browser.kill();
  await browserExited.catch(() => {});
  await rm(profile, { recursive: true, force: true, maxRetries: 8, retryDelay: 200 });
}
