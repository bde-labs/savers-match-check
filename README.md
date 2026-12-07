# Saver's Match Check

Catch Saver's Match percentage, contribution and match errors in synthetic household files before they reach a return.

[![Checks](https://github.com/bde-labs/savers-match-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/savers-match-check/actions/workflows/checks.yml) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

## Quickstart

Run directly with `uvx` or install with `pipx` (Python 3.9+, zero dependencies):

```sh
# Run without installing
uvx --from git+https://github.com/bde-labs/savers-match-check savers-match-check --rules path/to/RULES.json path/to/household.json

# Or install as a CLI command
pipx install git+https://github.com/bde-labs/savers-match-check
savers-match-check --rules path/to/RULES.json path/to/household.json

# Or clone the repository and run the module on the bundled synthetic samples
git clone https://github.com/bde-labs/savers-match-check.git && cd savers-match-check
python3 -B -m savers_match_check --rules RULES.json samples/drift.json
python3 -B -m savers_match_check --rules RULES.json samples/clean.json
bash check
```

The rules table is an input: pass `--rules RULES.json` (the repository ships the verified 2027 row). Without `--rules` the tool exits 2.

Output of `python3 -B -m savers_match_check --rules RULES.json samples/drift.json` (exit code 1):

```text
samples/drift.json:p1 magi-and-percentage error: applicable percentage mismatch; expected=19 stated=18.33
samples/drift.json:p1 magi-and-percentage warning: stated pct or match matches unrounded reduction (Notice 2026-48 floors reduction first); expected=19%/285.00 stated=18.33%/275.00
samples/drift.json:p1 match-and-destination error: match mismatch; expected=285.00 stated=275.00
```

This offline tool checks arithmetic for synthetic households against IRC 6433 and IRS Notice 2026-48, IRB 2026-35. The notice describes intended regulations; they are not final regulations. This is not tax advice. Use synthetic households only, never real returns or identifying information.

Run `python3 -B -m savers_match_check --rules RULES.json samples/clean.json`. Add `--json` for machine-readable results. Findings with errors exit 1; malformed inputs exit 2. Empty output or warnings alone exit 0. All files are validated before any results are printed.

The checker applies eligibility under IRC 6433(c), 152(f)(2), and Q&A B-1; MAGI and percentage under Q&A B-3, B-4, C-2, and I-1; contributions and distributions under IRC 6433(d) and Q&A B-2 and C-3; and match, election, and destination under IRC 6433(a), (e) and Q&A C-1, D-1, D-2, and E-2. Floor rounding of the percentage reduction is the notice's reading of IRC 6433.

For a married-filing-jointly household, a spouse's taxable distribution in the testing period counts only when the couple filed jointly for both the contribution year and the distribution year. The `mfj` filing status already proves the contribution year, so `spouse_joint_years` lists only the other joint years, such as the two prior years or the following year.

For 2028 onward, footnote 20 indexes the $41,000 joint threshold by the section 1(f)(3) cost-of-living adjustment from the 2026 base and rounds it to the nearest $1,000. Head of household uses three quarters of that threshold; single and married filing separately use one half. Range widths stay fixed. Supply a separately verified rules row for each later year; this tool does not calculate indexing.

## Contributing

Bug reports, new synthetic samples and rule corrections with a cited source are welcome.
Open an issue at https://github.com/bde-labs/savers-match-check/issues or start a thread at https://github.com/bde-labs/savers-match-check/discussions.
Run `bash check` before you send a pull request; it must exit 0.
