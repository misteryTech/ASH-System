// Cleveroaks: save the 51Talk Teacher Open Time table as a CSV.
// Paste in the browser Console (F12) on co.51talk.com > Teacher Open Time, on page 1.
// It only reads the table on the screen, clicks through the pages and downloads
// teacher-open-time.csv. It sends nothing anywhere and does not touch your login.
(async () => {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const clean = (n) => (n ? n.textContent.replace(/\s+/g, " ").trim() : "");
  const isTime = (t) => /^\d{1,2}:\d{2}$/.test(t);
  const isSlot = (t) => /^(opened|booked|closed)$/i.test(t);
  const table = [...document.querySelectorAll(".el-table")]
    .find((t) => [...t.querySelectorAll("thead th")].filter((th) => isTime(clean(th))).length >= 2);
  if (!table) return console.log("Table not found: open Teacher Open Time first.");

  const ths = [...table.querySelectorAll(".el-table__header-wrapper thead th")];
  const timeCols = ths.map((th, i) => [i, clean(th)]).filter(([, t]) => isTime(t));
  const firstTime = ths[timeCols[0][0]];

  // The teacher name drawn at the row's height, left of the time columns.
  const nameAt = (tr) => {
    tr.scrollIntoView({ block: "center" });
    const row = tr.getBoundingClientRect();
    const y = row.top + row.height / 2;
    const left = table.getBoundingClientRect().left;
    const stop = firstTime.getBoundingClientRect().left;
    for (let x = left + 8; x < stop; x += 15) {
      for (const el of document.elementsFromPoint(x, y)) {
        const cell = el.closest("td");
        const text = clean(cell);
        if (text && !isSlot(text) && !isTime(text)) return text;
      }
    }
    const own = [...tr.querySelectorAll("td")].map(clean).find((t) => t && !isSlot(t) && !isTime(t));
    return own || "";
  };

  const grab = () => [...table.querySelectorAll(".el-table__body-wrapper tbody tr")].map((tr) => {
    const tds = [...tr.querySelectorAll("td")];
    return [nameAt(tr), ...timeCols.map(([i]) => clean(tds[i]))];
  });

  const rows = [];
  for (let page = 1; page <= 200; page++) {
    const current = grab();
    rows.push(...current);
    const next = document.querySelector(".el-pagination .btn-next");
    if (!next || next.disabled) break;
    const first = current[0] ? current[0].join("|") : "";
    next.click();
    for (let i = 0; i < 50; i++) {
      await sleep(200);
      const now = grab();
      if (now[0] && now[0].join("|") !== first) break;
    }
  }

  const blank = rows.filter((r) => !r[0]).length;
  console.log("First names:", rows.slice(0, 3).map((r) => r[0]), `| rows without a name: ${blank}`);
  const head = ["Teacher name", ...timeCols.map(([, t]) => t)];
  const csv = [head, ...rows].map((r) => r.map((c) => `"${c.replace(/"/g, '""')}"`).join(",")).join("\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob(["﻿" + csv], { type: "text/csv" }));
  a.download = "teacher-open-time.csv";
  a.click();
  console.log(`Done: ${rows.length} teacher rows saved.`);
})();
