# GATES — add CSV export to the reports page

Written before any code. The Stop hook will not let the agent end its turn while a box below is `[ ]`.

- [ ] G1 unit tests: `npm test -- reports` → all pass, including the new `export.test.ts`
- [ ] G2 export works end to end: `curl -s localhost:3000/api/reports/42/export.csv | head -1` → `date,amount,category`
- [ ] G3 no regressions: `npm run lint && npm run typecheck` → exit 0
- [ ] G4 large report: `node scripts/seed.js --rows 100000 && time curl -s localhost:3000/api/reports/1/export.csv > /dev/null` → under 3 s
- [ ] G5 docs: README "Exports" section mentions the CSV columns

Rules: tick `[x]` only after running the check and seeing it pass. A gate that turns out not to apply
becomes `[~]` with a one-line reason, never a silent `[x]`.
