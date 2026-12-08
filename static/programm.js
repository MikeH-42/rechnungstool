// Ordnerauswahl über den Windows-Dialog und Lebenszeichen an das Programm
document.querySelectorAll("button.ordnerwahl").forEach(function (knopf) {
  knopf.addEventListener("click", function () {
    var feld = document.getElementById(knopf.dataset.ziel);
    var text = knopf.textContent;
    knopf.disabled = true;
    knopf.textContent = "Dialog geöffnet …";
    fetch("/ordner_waehlen", {method: "POST", headers: {"Content-Type": "application/json"},
                              body: JSON.stringify({start: feld.value || feld.placeholder || ""})})
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (d.pfad) { feld.value = d.pfad; }
        else if (d.fehler) { alert(d.fehler); }
      })
      .catch(function () { alert("Der Auswahldialog konnte nicht geöffnet werden. Bitte den Pfad eintippen."); })
      .finally(function () { knopf.disabled = false; knopf.textContent = text; });
  });
});
// Solange eine Seite sichtbar geöffnet ist, bleibt das Tool aktiv (sonst beendet es sich nach 60 Minuten)
setInterval(function () {
  if (document.visibilityState === "visible") { fetch("/api/aktiv", {method: "POST"}).catch(function () {}); }
}, 5 * 60 * 1000);
