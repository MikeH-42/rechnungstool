// Tabellen mit class="sortierbar" per Klick auf den Spaltenkopf sortieren (auf-/absteigend).
// Zellen können mit data-sort einen eigenen Sortierwert mitbringen (z. B. ISO-Datum oder Betrag).
(function () {
  function wert(td) {
    if (td.dataset.sort !== undefined && /^-?\d+(\.\d+)?$/.test(td.dataset.sort)) return { n: parseFloat(td.dataset.sort) };
    const roh = (td.dataset.sort !== undefined ? td.dataset.sort : td.textContent).trim();
    const zahl = roh.replace(/[€\s]/g, '').replace(/\./g, '').replace(',', '.');
    if (/^-?\d+(\.\d+)?$/.test(zahl) && !/^\d{1,2}\.\d{1,2}\.\d{4}$/.test(roh)) return { n: parseFloat(zahl) };
    const d = roh.match(/^(\d{1,2})\.(\d{1,2})\.(\d{4})/);
    if (d) return { s: d[3] + d[2].padStart(2, '0') + d[1].padStart(2, '0') };
    return { s: roh.toLocaleLowerCase('de') };
  }
  function vergleich(a, b) {
    if (a.n !== undefined && b.n !== undefined) return a.n - b.n;
    const x = a.s !== undefined ? a.s : String(a.n), y = b.s !== undefined ? b.s : String(b.n);
    if (x === '' && y !== '') return 1;
    if (y === '' && x !== '') return -1;
    return x.localeCompare(y, 'de', { numeric: true });
  }
  document.querySelectorAll('table.sortierbar').forEach(function (tabelle) {
    const koepfe = tabelle.querySelectorAll('thead th');
    koepfe.forEach(function (th, spalte) {
      if (th.classList.contains('nicht-sortieren')) return;
      th.classList.add('sortkopf');
      th.title = 'Klicken zum Sortieren';
      th.addEventListener('click', function () {
        const auf = th.dataset.richtung !== 'auf';
        koepfe.forEach(k => { delete k.dataset.richtung; });
        th.dataset.richtung = auf ? 'auf' : 'ab';
        const tbody = tabelle.tBodies[0];
        const zeilen = Array.from(tbody.rows).filter(r => r.cells.length > spalte);
        zeilen.sort(function (r1, r2) {
          const e = vergleich(wert(r1.cells[spalte]), wert(r2.cells[spalte]));
          return auf ? e : -e;
        });
        zeilen.forEach(r => tbody.appendChild(r));
      });
    });
  });
})();
