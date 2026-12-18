/* 魔方幻影 · 数据底座：只读 SQL 控制台 */
(() => {
  const Phantom = window.Phantom;
  const bootNode = document.getElementById("data-bootstrap");
  if (!bootNode) return;
  const boot = JSON.parse(bootNode.textContent);
  const esc = Phantom.escape;
  const sqlInput = document.getElementById("sql-input");
  const sqlResult = document.getElementById("sql-result");
  const sqlStatus = document.getElementById("sql-status");

  const renderResult = (result) => {
    if (!result.columns || !result.columns.length) {
      sqlResult.innerHTML = '<div class="empty empty--sm">执行成功，无结果集。</div>';
      return;
    }
    sqlResult.innerHTML = `
      <div class="table-wrap"><table>
        <thead><tr>${result.columns.map((column) => `<th>${esc(column)}</th>`).join("")}</tr></thead>
        <tbody>${result.rows
          .map(
            (row) =>
              `<tr>${result.columns.map((column) => `<td>${esc(row[column] ?? "")}</td>`).join("")}</tr>`,
          )
          .join("")}</tbody>
      </table></div>`;
  };

  const run = async () => {
    const sql = sqlInput.value.trim();
    if (!sql) return;
    const button = document.getElementById("sql-run");
    Phantom.setBusy(button, true, "执行中…");
    sqlStatus.textContent = "执行中…";
    try {
      const result = await Phantom.api("/api/data/query", {
        method: "POST",
        body: JSON.stringify({ sql, limit: 100, database: boot.database || "" }),
      });
      sqlStatus.textContent = `${result.rows.length} 行${result.truncated ? "（已截断）" : ""}`;
      renderResult(result);
    } catch (error) {
      sqlStatus.textContent = "失败";
      sqlResult.innerHTML = `<div class="empty empty--sm">${esc(error.message)}</div>`;
    } finally {
      Phantom.setBusy(button, false);
    }
  };

  document.getElementById("sql-run").addEventListener("click", run);
  document.getElementById("sql-example").addEventListener("click", () => {
    sqlInput.value = boot.database === "bank_scitech"
      ? `SELECT e.name AS enterprise, c.event_type, c.event_date, c.source_name, c.credibility
FROM personnel_events c
JOIN enterprises e ON e.id = c.enterprise_id
WHERE c.is_signal = 1 AND c.credibility = '高'
ORDER BY c.event_date DESC
LIMIT 20;`
      : `SELECT e.name, e.type, s.name AS substation,
       ROUND(m.load_rate * 100, 1) AS load_pct, m.measured_at
FROM measurements m
JOIN equipment e ON e.id = m.equipment_id
LEFT JOIN substations s ON s.id = e.substation_id
WHERE m.load_rate >= 0.85
ORDER BY m.load_rate DESC
LIMIT 20;`;
    sqlInput.focus();
  });
})();
