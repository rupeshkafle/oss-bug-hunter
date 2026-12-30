# Security review reference

Use when the code parses untrusted input or crosses a trust boundary. A
functional bug stays a normal public issue; a bug with a security consequence
(private data exposure, code execution, sandbox escape, DoS, SSRF, auth bypass)
follows the private-disclosure path in SKILL.md §8. Never post exploit details.

## 1. Map trust boundaries first

Write one list of every input the project does not control, and the sink it
reaches. Untrusted input includes: uploaded files and archives, HTTP response
bodies/headers/URLs, CLI or MCP arguments, webhook payloads, environment
variables, file paths from callers, and dependency/plugin output.

Common sinks to trace from each input:

- filesystem: `open`, `Path`, `shutil`, `os.remove`, symlink follow, temp paths
- process: `subprocess`, `shell=True`, `os.system`, `Popen`
- parsers: XML (`ElementTree`, `lxml`, `defusedxml`), YAML (`yaml.load`),
  pickle/marshal, JSON deserialization that builds objects
- archives: zip/tar/ole extraction, path traversal (`../`), symlinks, zip bombs,
  decompression ratio, nesting depth
- network: URL fetching (`requests.get(user_url)` -> SSRF), redirects,
  certificate verification, timeouts, response size
- output: Markdown/HTML injection when converted output is rendered by a
  consumer, log injection, error messages echoing absolute paths or tokens
- resources: unbounded reads, recursion, regexes built from input (ReDoS),
  decompression loops, image/PDF parsers

## 2. Run available SAST and dependency scanners

Run what is installed; record the command, version, and findings. Do not add a
scanner to the target repository.

| Stack | Commands |
|---|---|
| Python | `bandit -r <src> -q`, `ruff check --select S <src>`, `semgrep --config p/python <src>`, `pip-audit` |
| JS/TS | `semgrep --config p/javascript <src>`, `npm audit --omit=dev`, `osv-scanner scan .` |
| Go | `gosec ./...`, `go vet ./...`, `govulncheck ./...` |
| Rust | `cargo audit`, `cargo clippy -- -W clippy::all` |
| Java/Kotlin | `semgrep --config p/java <src>`, `./gradlew dependencyCheckAnalyze` or `mvn org.owasp:dependency-check-maven:check` |
| C/C++ | `cmake -DCMAKE_C_FLAGS="-fsanitize=address,undefined"`, `cppcheck --enable=warning,style <src>`, `scan-build make` |
| Any | `gitleaks detect --no-git`, `trufflehog filesystem <checkout>` (secrets) |

Treat scanner output as leads, not proof: each hit still needs a concrete
triggering input and observable consequence.

## 3. Manual CWE checklist

| CWE | Question to answer with code + input |
|---|---|
| CWE-22 path traversal | Can `..`, absolute paths, symlinks, or percent-encoded separators escape the intended directory? |
| CWE-78/77 command injection | Is any untrusted value concatenated into a shell command or argument list? |
| CWE-611 XXE | Is XML parsed with entity/DTD resolution enabled? |
| CWE-502/184 deserialization | Is pickle/eval/yaml.load/unsafe object construction reachable from input? |
| CWE-400/770 resource exhaustion | Are reads, decompression, recursion, page/image counts, and regexes bounded? (zip bombs, thumbnail bombs) |
| CWE-918 SSRF | Does a user-supplied URL reach a network call without scheme/host/IP policy (loopback, link-local, metadata 169.254.169.254)? |
| CWE-601/79 output injection | Can input text break out of the delivered Markdown/HTML (raw HTML, `<script>`, unescaped links/attributes)? |
| CWE-798/532/200 secrets | Are tokens, keys, cookies, or private paths written to logs, errors, cache files, or markdown body? |
| CWE-362 race | Is a temp file or directory predictable/shared? check-then-use gaps (TOCTOU)? |
| CWE-787/125/190 memory | Bounds, integer overflow, signedness, lifetime, use-after-free (C/C++/Rust unsafe) |
| CWE-476 null deref | Can missing fields from a real message/response reach an unchecked dereference? |
| CWE-295 TLS | `verify=False`, disabled hostname check, trust-all callbacks |
| CWE-209 info exposure | Does a public error/summary leak local paths, usernames, tokens? |

Map each suspected bug to one CWE and state the violated property. No CWE and
no impact statement means it is a functional bug or noise, not a security report.

## 4. Prove impact safely

- Reproduce against a local fixture/server, never a third-party system or a real
  credential. Use `127.0.0.1` listeners to prove SSRF/local-file reachability.
- Record the exact input, the code path, and the observable consequence.
- Redact secrets and private paths from every artifact and from the draft.
- Do not write a weaponized exploit; a minimal proof of the consequence is enough
  for a private report.

## 5. Disclosure path

1. Read the repository `SECURITY.md` / `SUPPORT.md` for the reporting channel.
2. Run the prior-art search for the CWE, advisory (`GHSA-`), and closed security
   issues; link existing advisories to the user.
3. Do not call `oss_guard_create_issue` for a security finding. Report the
   finding, evidence, and suggested private channel to the user and let them
   decide.
4. Only if the project explicitly accepts public security issues (its SECURITY.md
   says so) may a normal public issue be drafted; never include exploit steps,
   tokens, or private data.
