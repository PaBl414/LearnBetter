"use strict";

const login = document.querySelector("#account-login");
const form = document.querySelector("#pairing");
const statusLine = document.querySelector("#status");

async function api(path, body) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body)
  };
  const response = await fetch("/api/v1/" + path, options);
  if (!response.ok) throw new Error(String(response.status));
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
  const captchaBlock = document.querySelector("#registration-captcha");
  const adminBlock = document.querySelector("#registration-admin");
  const captchaImage = document.querySelector("#registration-image");
  const caseLabel = document.querySelector("#registration-case");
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
    activeCase = result.case || null;
    nonce = result.captcha || null;
    try {
      if (activeCase) sessionStorage.setItem("lernbetter.registration", activeCase);
      else sessionStorage.removeItem("lernbetter.registration");
    } catch { /* The server can resume using its own signals. */ }
    captchaBlock.hidden = result.status !== "captcha";
    adminBlock.hidden = result.status !== "admin";
    if (result.status === "captcha") {
      captchaImage.src = "/api/v1/auth/captcha/" + nonce;
      login.elements.captcha.value = "";
      login.elements.captcha.focus();
      statusLine.textContent = result.incorrect ? "Nieprawidłowy kod. Spróbuj z nowym obrazkiem."
        : "Przepisz kod i kliknij „Utwórz konto”.";
    } else if (result.status === "admin") {
      caseLabel.textContent = activeCase;
      login.elements.code.value = "";
      login.elements.code.focus();
      statusLine.textContent = result.incorrect ? "Kod jest błędny, wygasł lub został już wykorzystany."
        : "Rejestracja wymaga jednorazowego kodu administratora.";
    } else if (result.status === "wait") {
      const until = Date.now() + result.retry_after * 1000;
      const update = () => {
        const seconds = Math.ceil((until - Date.now()) / 1000);
        if (seconds <= 0) {
          window.clearInterval(timer);
          statusLine.textContent = "Czas upłynął. Kliknij „Utwórz konto”, aby dokończyć.";
        } else {
          statusLine.textContent = "Spróbuj ponownie za " + Math.floor(seconds / 60) + " min " + seconds % 60 + " s.";
        }
      };
      timer = window.setInterval(update, 500);
      update();
    } else {
      statusLine.textContent = result.status === "invalid_name" ? "Sprawdź nazwę konta."
        : "Nie udało się utworzyć konta z tą nazwą.";
    }
  }

  buttons.forEach(button => { button.disabled = false; });
  login.addEventListener("submit", async event => {
    event.preventDefault();
    const mode = event.submitter?.value === "register" ||
      (!event.submitter && (!captchaBlock.hidden || !adminBlock.hidden)) ? "register" : "login";
    buttons.forEach(button => { button.disabled = true; });
    window.clearInterval(timer);
    statusLine.textContent = "";
    try {
      const credentials = { name: login.elements.name.value, password: login.elements.password.value };
      const result = await api("auth/" + mode, mode === "register" ? {
        ...credentials, fingerprint, case: activeCase, nonce,
        captcha: captchaBlock.hidden ? null : login.elements.captcha.value,
        code: adminBlock.hidden ? null : login.elements.code.value,
      } : credentials);
      if (result.ok) {
        try { sessionStorage.removeItem("lernbetter.registration"); } catch { /* Optional. */ }
        login.elements.password.value = "";
        location.reload();
      } else {
        displayRegistration(result);
      }
    } catch (error) {
      statusLine.textContent = ({
        401: "Nieprawidłowa nazwa lub hasło.",
        422: "Sprawdź nazwę i wpisz hasło o długości co najmniej 12 znaków.",
        429: "Odczekaj chwilę przed kolejną próbą."
      })[error.message] || "Serwer jest niedostępny.";
    } finally {
      buttons.forEach(button => { button.disabled = false; });
    }
  });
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
