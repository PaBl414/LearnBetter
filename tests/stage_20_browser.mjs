import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { resolve, join } from "node:path";
import { pathToFileURL } from "node:url";
import { setTimeout as delay } from "node:timers/promises";
import { once } from "node:events";

const ORIGIN = process.env.LERNBETTER_TEST_ORIGIN ?? "https://127.0.0.1:8443";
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
      if (!["ENOENT","EBUSY","EACCES"].includes(error.code)) throw error;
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
    const result = await command("Runtime.evaluate", { expression, returnByValue: true, userGesture: true, awaitPromise: true });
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

  async function duringNavigation(expression) {
    try { return await evaluate(expression); }
    catch (error) {
      if (/context|navigated|disposed/i.test(error.message)) return undefined;
      throw error;
    }
  }
  async function waitFor(expression) {
    for (let i=0; i<120; i++) {
      if (await duringNavigation(expression)) return;
      await delay(80);
    }
    throw new Error("Missing browser state: " + expression + " | " + await evaluate("location.href + ' ' + document.body.innerText") + " | " + runtimeErrors.join(", ") + " | " + externalRequests.join(", "));
  }
  async function keyboard(name, code, windowsVirtualKeyCode) {
    for (const type of ["keyDown", "keyUp"]) {
      await command("Input.dispatchKeyEvent", { type, key: name, code, windowsVirtualKeyCode,
        text: type === "keyDown" && name === "Enter" ? "\r" : "" });
    }
  }
  await command("Page.enable");
  await command("Runtime.enable");
  await command("Network.enable");
  await command("Emulation.setFocusEmulationEnabled", { enabled: true });
  await command("Page.bringToFront");
  await command("Emulation.setDeviceMetricsOverride", { width: 1280, height: 900, deviceScaleFactor: 1, mobile: false });
  await command("Page.navigate", { url: ORIGIN + "/" });
  await waitFor('!!document.querySelector("#pairing button:enabled")');
  await evaluate(`const runPair = document.querySelector("#pairing");
    runPair.elements.name.value = "Test Chromium";
    runPair.requestSubmit();`);
  await waitFor('!!document.querySelector(".empty button")');
  await evaluate('document.querySelector(".empty button").click()');
  await evaluate('Array.from(document.querySelectorAll("dialog[open] button")).find(b => b.textContent.includes("przyk")).click()');
  await waitFor('!!document.querySelector(".flashcard")');



  const base=ORIGIN;
  const get=path=>command("Page.navigate",{url:base+path});
  const payload = await evaluate(`(async ()=>{
    const fields=await (await fetch("/api/v1/preferences")).json();
    const library=await (await fetch("/api/v1/library")).json();
    const id=library.find(row=>row.kind==="set").id;
    const run=async (path, data)=>{
      const response=await fetch("/api/v1/"+path,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});
      if(!response.ok) throw new Error(path+" "+response.status+" "+await response.text());
      return response.json();
    };
    const envelope=()=>({operation_id:crypto.randomUUID(),base_revision:0,installation_id:fields.installation_id});
    const settings={filters:{set_id:id},count:1,weights:{written:1}};
    const preview=await run("exams/preview",settings);
    const exam=await run("exams",{...envelope(),settings,token:preview.token});
    const snapshot=await (await fetch("/api/v1/exams/"+exam.id)).json();
    await run("exams/"+exam.id+"/action",{...envelope(),base_revision:snapshot.revision,operation:{action:"submit",confirm_blank:true}});
    return {id, exam:exam.id, title:library.find(row=>row.id===id).title};
  })()`);
  const checks=[
    ["/","Twoja nauka"],
    ["/library","Biblioteka"],
    ["/material/"+payload.id,payload.title],
    ["/edit/"+payload.id,"Edytuj zestaw"],
    ["/learn?set="+payload.id,"Ucz się"],
    ["/exam?set="+payload.id,"Test z zestawu"],
    ["/exam/"+payload.exam,"Wynik testu"],
    ["/games?set="+payload.id,"Gry"],
    ["/flashcards?set="+payload.id,"Fiszki i powtórki"],
    ["/documents","Dokumenty"],
    ["/rooms","Wspólna nauka"],
    ["/offline","Nauka offline"],
    ["/assistant","Lokalny asystent"],
  ];
  const measurements=[];
  for(const [path,title] of checks) {
    await get(path);
    await waitFor('document.querySelector("main h1")?.textContent.trim()==='+JSON.stringify(title));
    for (const width of [1440,640,390]) {
      await command("Emulation.setDeviceMetricsOverride",{width,height:900,deviceScaleFactor:1,mobile:false});
      await delay(50);
      const screen=await evaluate(`({scroll:document.documentElement.scrollWidth,
        controls:[...document.querySelectorAll("main button:not([disabled]), main input:not([disabled]):not([type=hidden]), main select:not([disabled])")].filter(e=>e.getBoundingClientRect().width>0).map(e=>((e.type==="checkbox"||e.type==="radio")&&e.labels?.length?e.labels[0]:e).getBoundingClientRect().height)})`);
      measurements.push({path:path.split("?")[0].replace(payload.id,"set").replace(payload.exam,"result"),width,scroll:screen.scroll,
        minControl:screen.controls.length?Math.min(...screen.controls):null});
    }
    await key("Tab","Tab",9);
    assert.ok(await evaluate('document.activeElement && document.activeElement!==document.body'));
  }
  await get("/diagnostics");
  await waitFor('document.readyState==="complete" && !document.body.innerText.includes("Internal Server Error")');
  assert.deepEqual(externalRequests.filter(url=>!url.startsWith(base+"/")),[]);
  assert.deepEqual(runtimeErrors,[]);
  console.log(JSON.stringify({views:checks.length,measurements,externalHttp:0}));

} finally { socket?.close(); browser.kill(); await browserExited; await rm(profile,{recursive:true,force:true,maxRetries:8,retryDelay:200}); }