'use strict';
// Set up, as the How to run tab presses it. The first press in a folder asks which branch it
// runs on (R744, a 202 with `asks`); the person says yes to the checked-out one, and that
// answer is the press that starts the run. The run's stream is left open, never awaited.
async function pressSetup(url, headers, body, check, branch) {
  const press = (b) => fetch(url, {
    method: 'POST', headers: { 'Content-Type': 'application/json', ...headers }, body: JSON.stringify(b),
  });
  const first = await press(body).catch(() => null);
  const ask = first && first.status === 202 ? ((await first.json().catch(() => ({}))).asks || [])[0] : null;
  check(`5a. the first press asks to confirm the checked-out branch \`${branch}\``,
    !!ask && ask.id.startsWith('branch-') && ask.question.includes(`\`${branch}\``), JSON.stringify(ask));
  if (ask) press({ answer: { id: ask.id, value: ask.options[0] } }).then((r) => r.text()).catch(() => {});
  else if (first) first.text().catch(() => {});
}

module.exports = { pressSetup };
