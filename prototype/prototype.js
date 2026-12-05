"use strict";

const screenSelect = document.querySelector("#screen");
const widthSelect = document.querySelector("#width");
const viewport = document.querySelector("#viewport");
const preview = document.querySelector("#preview");
const cards = [
  { term: "Allel", definition: "Wariant danego genu" },
  { term: "Genotyp", definition: "Zestaw posiadanych alleli" }
];
let cardIndex = 0;
let showTerm = false;
let testCorrect = null;

function navigationButton(screen, label, emphasis = "") {
  return `<button type="button" class="${emphasis}" data-screen="${screen}">${label}</button>`;
}

function renderLayout(content, session = false) {
  const sidebar = `<aside class="side"><h2>Moja nauka</h2><nav aria-label="Moja nauka">
    ${navigationButton("home", "Główna")}
    ${navigationButton("library", "Biblioteka")}
    ${navigationButton("set", "Biologia")}
  </nav></aside>`;
  return `<header class="top">
    <strong class="brand">LernBetter</strong>
    ${navigationButton("library", "Biblioteka")}
    ${navigationButton("editor", "Utwórz")}
  </header>
  <div class="full ${session ? "session" : "layout"}">
    <main>${content}</main>${session ? "" : sidebar}
  </div>`;
}

const screens = {
  home: () => renderLayout(`
    <h1>Twoja nauka</h1>
    <section class="panel highlight"><p class="eyebrow">Przerwana sesja · 3 z 7</p>
      <h2>Genetyka · podstawy</h2>${navigationButton("learn", "Wznów naukę", "primary")}
    </section>
    <section class="panel"><h2>Na dziś</h2><p>8 fiszek do powtórki.</p>
      ${navigationButton("set", "Otwórz zestaw")}</section>
  `),
  library: () => renderLayout(`
    <h1>Biblioteka</h1>
    <div class="actions"><strong>Zestawy</strong><span>· Foldery · Opracowania</span></div>
    <label class="field">Filtruj tytuły <input id="filter" type="search"></label>
    <p id="library-empty" role="status" hidden>Brak pasujących zestawów.</p>
    <section class="panel" id="library-entry"><p class="eyebrow">Biologia · ${cards.length} pojęcia</p>
      <h2>Genetyka · podstawy</h2>${navigationButton("set", "Otwórz zestaw", "primary")}</section>
  `),
  set: () => renderLayout(`
    <p class="eyebrow">Biblioteka / Biologia</p><h1>Genetyka · podstawy</h1>
    <div class="modes" aria-label="Tryby nauki">
      ${navigationButton("learn", "Ucz się", "primary")}
      ${navigationButton("test", "Test")}
      ${navigationButton("editor", "Edytuj")}
    </div>
    <button class="card" type="button" data-action="flip" aria-label="Odwróć fiszkę">
      <span id="card-text" aria-live="polite">${cardText()}</span>
    </button>
    <div class="actions">
      <button type="button" data-action="previous">Poprzednia fiszka</button>
      <span id="card-count" aria-live="polite">${cardIndex + 1} z ${cards.length}</span>
      <button type="button" data-action="next">Następna fiszka</button>
    </div>
    <section class="panel"><h2>Pojęcia w zestawie</h2>
      ${cards.map(({ term, definition }) =>
        `<div class="row"><strong>${term}</strong><span>${definition}</span></div>`).join("")}
    </section>
  `),
  editor: () => renderLayout(`
    <h1>Edytuj zestaw</h1>
    <div class="actions">${navigationButton("set", "Wróć do zestawu")} <span>Podgląd edycji</span></div>
    <label class="field">Tytuł <input value="Genetyka · podstawy"></label>
    <label class="field">Opis <textarea rows="2">Najważniejsze pojęcia.</textarea></label>
    <section class="panel"><h2>Karta 1</h2><div class="editor-row">
      <label class="field">Pojęcie <input value="Allel"></label>
      <label class="field">Definicja <textarea rows="2">Wariant danego genu</textarea></label>
    </div></section>
  `),
  learn: () => renderLayout(`
    <div class="actions">${navigationButton("set", "Zestaw")} <span>Runda 1 · 3 z 7</span></div>
    <progress max="7" value="3" aria-label="Postęp rundy"></progress>
    <h1>Ucz się</h1>
    <section class="panel"><h2>Wariant danego genu</h2>
      <p>Wybierz pojęcie.</p>
      <button class="answer" type="button" data-answer="correct">Allel</button>
      <button class="answer" type="button" data-answer="incorrect">Genotyp</button>
      <button class="answer" type="button" data-answer="incorrect">Fenotyp</button>
      <p id="feedback" aria-live="polite"></p>
    </section>
  `, true),
  test: () => renderLayout(`
    <div class="actions">${navigationButton("set", "Zestaw")} <span>Test próbny · 1 pytanie</span></div>
    <h1>Test z genetyki</h1>
    <form class="panel" id="test-form"><fieldset><legend>Jak nazywa się wariant danego genu?</legend>
      <label class="field">Odpowiedź <input name="answer" autocomplete="off" required></label>
    </fieldset><button type="submit" class="primary">Oddaj test</button></form>
  `, true),
  result: () => renderLayout(`
    <h1>Wynik testu</h1>
    <section class="panel highlight"><h2 id="score">${testCorrect === false ? "0 z 1 · 0%" : "1 z 1 · 100%"}</h2><p>${testCorrect === null ? "Przykładowy wynik" : "Genetyka · podstawy"}</p></section>
    <section class="panel"><h2>Omówienie</h2><p>Wariant danego genu to allel.</p>
      ${navigationButton("learn", "Powtórz materiał", "primary")}
      ${navigationButton("test", "Spróbuj ponownie")}
    </section>
  `, true)
};

function cardText() {
  const { term, definition } = cards[cardIndex];
  return showTerm ? term : definition;
}

function renderScreen(screen, focusHeading = false) {
  screenSelect.value = screen;
  preview.innerHTML = screens[screen]();
  if (focusHeading) {
    const heading = preview.querySelector("h1");
    heading.tabIndex = -1;
    heading.focus();
  }
}

screenSelect.addEventListener("change", () => renderScreen(screenSelect.value));
widthSelect.addEventListener("change", () => {
  viewport.style.width = widthSelect.value === "auto" ? "" : `${widthSelect.value}px`;
});

preview.addEventListener("click", (event) => {
  const button = event.target.closest("button");
  if (!button) return;

  if (button.dataset.screen) {
    renderScreen(button.dataset.screen, true);
  } else if (button.dataset.action) {
    if (button.dataset.action === "flip") {
      showTerm = !showTerm;
    } else {
      const step = button.dataset.action === "next" ? 1 : -1;
      cardIndex = (cardIndex + step + cards.length) % cards.length;
      showTerm = false;
    }
    preview.querySelector("#card-text").textContent = cardText();
    preview.querySelector("#card-count").textContent = `${cardIndex + 1} z ${cards.length}`;
  } else if (button.dataset.answer) {
    const correct = button.dataset.answer === "correct";
    preview.querySelectorAll("[data-answer]").forEach((choice) => {
      choice.classList.remove("correct", "incorrect");
    });
    button.classList.add(correct ? "correct" : "incorrect");
    document.querySelector("#feedback").textContent = correct ? "Poprawnie." : "Poprawna odpowiedź to allel.";
  }
});

preview.addEventListener("input", (event) => {
  if (event.target.id !== "filter") return;
  const entry = document.querySelector("#library-entry");
  entry.hidden = !entry.querySelector("h2").textContent.toLocaleLowerCase("pl")
    .includes(event.target.value.trim().toLocaleLowerCase("pl"));
  preview.querySelector("#library-empty").hidden = !entry.hidden;
});

preview.addEventListener("submit", (event) => {
  if (event.target.id !== "test-form") return;
  event.preventDefault();
  const answer = new FormData(event.target).get("answer").trim();
  if (!answer) {
    event.target.elements.answer.value = "";
    event.target.reportValidity();
    return;
  }
  testCorrect = answer.toLocaleLowerCase("pl") === "allel";
  renderScreen("result", true);
});

renderScreen(screenSelect.value);

if (location.protocol === "https:" && location.pathname === "/prototype/index.html") {
  const connection = new WebSocket("/api/v1/connection");
  connection.addEventListener("close", async () => {
    try {
      const response = await fetch("/api/v1/device");
      if (response.status === 401) location.replace("/");
    } catch {
      // The local preview remains readable while the server is unreachable.
    }
  });
}
