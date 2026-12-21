import { expiredSessionKey, failureCode, failureText, portalLanguageKey } from "./api-errors.mjs";

const login = document.querySelector("#account-login");
const form = document.querySelector("#pairing");
const statusLine = document.querySelector("#status");

let language = navigator.language.startsWith("en") ? "en" : "pl";
if (login) {
  try {
    language = sessionStorage.getItem(portalLanguageKey) ?? language;
    if (sessionStorage.getItem(expiredSessionKey)) {
      sessionStorage.removeItem(expiredSessionKey);
      statusLine.textContent = failureText("session_expired", translate) + " " +
        translate("Zmiany bez potwierdzenia zapisu mogły zostać utracone.",
          "Changes without a save confirmation may have been lost.");
    }
  } catch { /* Optional display preferences. */ }
}

function translate(pl, en) { return language === "en" ? en : pl; }

async function api(path, body) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body)
  };
  let response;
  try { response = await fetch("/api/v1/" + path, options); }
  catch { throw Object.assign(new Error("0"), { code: "lan_unreachable" }); }
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const code = response.status === 401 ? undefined : failureCode(response.status, body.code);
    throw Object.assign(new Error(String(response.status)), { code });
  }
  return response.json();
}

function registrationFingerprint() {
  const agent = navigator.userAgent;
  const platform = /iPhone|iPad|iPod/i.test(agent) ? "ios" : /Android/i.test(agent) ? "android"
    : /Windows/i.test(agent) ? "windows" : /CrOS/i.test(agent) ? "chromeos"
    : /Macintosh/i.test(agent) ? "mac" : /Linux/i.test(agent) ? "linux" : "";
  const browser = /Edg(?:A|iOS)?\//.test(agent) ? "edge" : /OPR\//.test(agent) ? "opera"
    : /Firefox|FxiOS/.test(agent) ? "firefox" : /Chrome|CriOS/.test(agent) ? "chrome"
    : /Safari/.test(agent) ? "safari" : "";
  const screenClass = value => Math.max(1, Math.min(39, Math.round(value / 200)));
  const cores = navigator.hardwareConcurrency;
  let zone = "";
  try { zone = Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch { /* Optional signal. */ }
  return {
    platform, browser, language: navigator.language || "", zone,
    screen: screen.width > 0 && screen.height > 0 ? screenClass(screen.width) + "x" + screenClass(screen.height) : "",
    cores: cores > 0 ? String(Math.min(32, 2 ** Math.floor(Math.log2(cores)))) : "",
    touch: Number.isFinite(navigator.maxTouchPoints) ? (navigator.maxTouchPoints ? "yes" : "no") : "",
    depth: Number.isFinite(screen.colorDepth) ? String(screen.colorDepth) : "",
  };
}

if (login) {
  const buttons = Array.from(login.querySelectorAll("button"));
  const modes = Array.from(document.querySelectorAll(".portal-modes button"));
  const registrationError = document.querySelector("#registration-error");
  const submitLogin = login.querySelector('button[value="login"]');
  const submitRegister = login.querySelector('button[value="register"]');
  let mode = "login", busy = false;
  function clearFieldErrors() {
    for (const field of login.querySelectorAll('[aria-invalid]')) field.removeAttribute("aria-invalid");
    registrationError.hidden = true;
    registrationError.textContent = "";
  }
  function setMode(next) {
    mode = next;
    login.dataset.mode = mode;
    modes.forEach(button => { button.setAttribute("aria-pressed", String(button.dataset.mode === mode)); button.disabled = busy; });
    submitLogin.hidden = mode !== "login";
    submitRegister.hidden = mode !== "register";
    submitLogin.disabled = busy || submitLogin.hidden;
    submitRegister.disabled = busy || submitRegister.hidden;
    login.elements.password.autocomplete = mode === "register" ? "new-password" : "current-password";
    if (mode === "login") { captchaBlock.hidden = true; adminBlock.hidden = true; countdown.hidden = true; window.clearInterval(timer); }
  }
  const assistanceBlock = document.querySelector("#registration-assistance");
  const captchaBlock = document.querySelector("#registration-captcha");
  const adminBlock = document.querySelector("#registration-admin");
  const captchaImage = document.querySelector("#registration-image");
  const caseLabel = document.querySelector("#registration-case");
  const countdown = document.querySelector("#registration-countdown");
  const fingerprint = registrationFingerprint();
  for (const input of [login.elements.captcha, login.elements.code]) {
    input.addEventListener("keydown", event => {
      if (event.key === "Enter") {
        event.preventDefault();
        login.requestSubmit(login.querySelector('button[value="register"]'));
      }
    });
  }
  let activeCase = null;
  let nonce = null;
  let timer = null;
  try { activeCase = sessionStorage.getItem("lernbetter.registration"); } catch { /* Cookie still resumes the case. */ }

  function displayRegistration(result) {
    window.clearInterval(timer);
    countdown.hidden = true;
    activeCase = result.case || null;
    nonce = result.captcha || null;
    try {
      if (activeCase) sessionStorage.setItem("lernbetter.registration", activeCase);
      else sessionStorage.removeItem("lernbetter.registration");
    } catch { /* The server can resume using its own signals. */ }
    assistanceBlock.hidden = !result.assistance;
    captchaBlock.hidden = result.status !== "captcha";
    adminBlock.hidden = result.status !== "admin";
    if (result.status === "captcha") {
      captchaImage.src = "/api/v1/auth/captcha/" + nonce;
      login.elements.captcha.value = "";
      if (result.assistance) {
        document.querySelector("#assistance-case").textContent = activeCase;
        assistanceBlock.focus();
      } else login.elements.captcha.focus();
      if (result.incorrect) { registrationError.hidden = false; registrationError.textContent = "Nieprawidłowy kod. Spróbuj z nowym obrazkiem."; login.elements.captcha.setAttribute("aria-invalid","true"); }
      else statusLine.textContent = "Przepisz kod i kliknij „Utwórz konto”.";
    } else if (result.status === "admin") {
      caseLabel.textContent = activeCase;
      login.elements.code.value = "";
      login.elements.code.focus();
      if (result.incorrect) { registrationError.hidden = false; registrationError.textContent = "Kod jest błędny, wygasł lub został już wykorzystany."; login.elements.code.setAttribute("aria-invalid","true"); }
      else statusLine.textContent = "Rejestracja wymaga jednorazowego kodu administratora.";
    } else if (result.status === "wait") {
      const until = Date.now() + result.retry_after * 1000;
      statusLine.textContent = "Rejestracja jest wstrzymana. Poinformujemy, gdy minie czas oczekiwania.";
      countdown.hidden = false;
      const update = () => {
        const seconds = Math.ceil((until - Date.now()) / 1000);
        if (seconds <= 0) {
          window.clearInterval(timer);
          countdown.hidden = true;
          statusLine.textContent = translate("Czas upłynął. Kliknij „Utwórz konto”, aby dokończyć.",
            "The wait is over. Click “Create account” to finish.");
        } else {
          countdown.textContent = "Spróbuj ponownie za " + Math.floor(seconds / 60) + " min " + seconds % 60 + " s.";
        }
      };
      timer = window.setInterval(update, 500);
      update();
    } else {
      statusLine.textContent = result.status === "invalid_name" ? "Sprawdź nazwę konta."
        : "Nie udało się utworzyć konta z tą nazwą.";
    }
  }

  let requestAssistance = false;
  login.querySelector('button[value="assistance"]').addEventListener("click", () => {
    requestAssistance = true;
    try { login.requestSubmit(login.querySelector('button[value="register"]')); }
    finally { requestAssistance = false; }
  });
  buttons.forEach(button => { button.disabled = false; });
  setMode(activeCase ? "register" : "login");
  modes.forEach(button => button.addEventListener("click", () => { if (!busy) { clearFieldErrors(); statusLine.textContent = ""; setMode(button.dataset.mode); } }));
  login.addEventListener("input", event => { if (event.target instanceof HTMLInputElement) event.target.removeAttribute("aria-invalid"); });
  login.addEventListener("submit", async event => {
    event.preventDefault();
    if (busy) return;
    const assistance = requestAssistance;
    busy = true;
    setMode(mode);
    buttons.forEach(button => { button.disabled = true; });
    clearFieldErrors();
    window.clearInterval(timer);
    countdown.hidden = true;
    statusLine.textContent = "";
    try {
      const credentials = { name: login.elements.name.value, password: login.elements.password.value };
      const result = await api("auth/" + mode, mode === "register" ? {
        ...credentials, fingerprint, case: activeCase, nonce, assistance,
        captcha: assistance || captchaBlock.hidden ? null : login.elements.captcha.value,
        code: adminBlock.hidden ? null : login.elements.code.value,
      } : credentials);
      if (result.ok) {
        try { localStorage.setItem("lernbetter-session-changed", String(Date.now())); } catch { /* Optional cross-tab signal. */ }
        if(typeof BroadcastChannel!=="undefined"){const channel=new BroadcastChannel("lernbetter-session");channel.postMessage("verify");channel.close();}

        try { sessionStorage.removeItem("lernbetter.registration"); } catch { /* Optional. */ }
        login.elements.password.value = "";
        location.reload();
      } else {
        displayRegistration(result);
      }
    } catch (error) {
      if (["401", "422"].includes(error.message)) { login.elements.name.setAttribute("aria-invalid","true"); login.elements.password.setAttribute("aria-invalid","true"); }
      statusLine.textContent = failureText(error.code, translate) ?? ({
        401: translate("Nieprawidłowa nazwa lub hasło.", "Incorrect username or password."),
        422: translate("Sprawdź nazwę i wpisz hasło o długości co najmniej 12 znaków.",
          "Check the username and enter a password of at least 12 characters.")
      })[error.message] ?? translate("Nie udało się dokończyć operacji. Spróbuj ponownie.", "Could not finish the operation. Try again.");
    } finally {
      busy = false;
      buttons.forEach(button => { button.disabled = false; });
      setMode(mode);
    }
  });
  const recovery = document.querySelector("#account-recover");
  if (recovery) {
    const submit = recovery.querySelector("button");
    const status = recovery.querySelector('[role="status"]');
    submit.disabled = false;
    recovery.addEventListener("input", event => { event.target.removeAttribute("aria-invalid"); });
    recovery.addEventListener("submit", async event => {
      event.preventDefault();
      const { name, code, password, confirmation } = recovery.elements;
      if (password.value !== confirmation.value) {
        status.textContent = "Hasła muszą być jednakowe."; confirmation.setAttribute("aria-invalid","true"); confirmation.focus();
        return;
      }
      submit.disabled = true;
      try {
        await api("auth/recover", { name: name.value, code: code.value, password: password.value });
        login.elements.name.value = name.value;
        recovery.reset();
        status.textContent = "Hasło zostało zmienione. Zaloguj się nowym hasłem.";
      } catch (error) {
        status.textContent = failureText(error.code, translate) ??
          translate("Sprawdź nazwę konta i kod odzyskiwania.", "Check the account name and recovery code.");
      } finally { submit.disabled = false; }
    });
  }
} else if (form) {
  form.querySelector("button").disabled = false;
  form.addEventListener("submit", async event => {
    event.preventDefault();
    const submit = form.querySelector("button");
    const codeArea = document.querySelector("#code-area");
    submit.disabled = true;
    codeArea.hidden = true;
    statusLine.textContent = "Wysyłam prośbę…";
    try {
      const pair = await api("pair", { name: form.elements.name.value });
      document.querySelector("#code").textContent = pair.code;
      codeArea.hidden = false;
      statusLine.textContent = "Czekam na decyzję właściciela.";
      while (true) {
        await new Promise(resolve => setTimeout(resolve, 1200));
        const result = await api("pair/status", {});
        if (result.state === "approved") {
          location.reload();
          return;
        }
        if (result.state === "expired") {
          statusLine.textContent = "Prośba wygasła lub została odrzucona.";
          codeArea.hidden = true;
          break;
        }
      }
    } catch (error) {
      codeArea.hidden = true;
      if (error.message === "409") {
        location.reload();
        return;
      }
      statusLine.textContent = error.message === "429"
        ? "Za dużo próśb. Spróbuj za chwilę."
        : "Nie udało się połączyć. Sprawdź adres i nazwę urządzenia.";
    } finally {
      submit.disabled = false;
    }
  });
} else {
  const preview = document.querySelector("#open-preview");
  const audioCheck = document.querySelector("#audio-check");
  const audioStatus = document.querySelector("#audio-status");
  const audioPreview = document.querySelector("#audio-preview");
  const mic = document.querySelector("#check-mic");
  let audioUrl;

  mic.addEventListener("click", async () => {
    mic.disabled = true;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      stream.getTracks().forEach(track => track.stop());
      audioStatus.textContent = "Mikrofon dostępny.";
    } catch {
      audioStatus.textContent = "Mikrofon niedostępny. Możesz wybrać plik audio.";
    } finally {
      mic.disabled = false;
    }
  });
  document.querySelector("#audio-file").addEventListener("change", event => {
    if (audioUrl) URL.revokeObjectURL(audioUrl);
    const file = event.target.files[0];
    audioUrl = file ? URL.createObjectURL(file) : undefined;
    audioPreview.hidden = !file;
    if (file) audioPreview.src = audioUrl;
    else audioPreview.removeAttribute("src");
  });

  api("device").then(device => {
    statusLine.textContent = device.name + " · " + (device.role === "edit" ? "Nauka i edycja" : "Nauka");
    const connection = new WebSocket("/api/v1/connection");
    connection.addEventListener("open", () => {
      preview.hidden = false;
      audioCheck.hidden = false;
    });
    connection.addEventListener("close", async () => {
      preview.hidden = true;
      audioCheck.hidden = true;
      audioPreview.pause();
      try {
        await api("device");
        statusLine.textContent = "Połączenie przerwane. Odśwież stronę.";
      } catch (error) {
        if (error.message === "401") location.reload();
        else statusLine.textContent = "Serwer jest niedostępny.";
      }
    });
  }).catch(error => {
    if (error.message === "401") location.reload();
    else statusLine.textContent = "Serwer jest niedostępny.";
  });
}
