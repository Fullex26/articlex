# Security policy

## Reporting

Report vulnerabilities privately to the repository owner. Do not include session cookies, publisher credentials, full browser profiles, or copyrighted article bodies in GitHub issues.

## URL and network safety

`articlex` accepts untrusted URLs, so it:

- permits only HTTP(S);
- rejects credentials embedded in URLs;
- rejects localhost and non-public IP ranges;
- resolves hostnames and pins each connection to a validated public IP while preserving HTTP Host and TLS SNI;
- revalidates every redirect target;
- bounds redirects, response size, timeouts, and retries.

DNS resolution is repeated at transport dispatch and the connection is made to that validated public IP, closing the application-level DNS-rebinding window. Deployments processing adversarial URLs at service scale should still add network-level egress controls as defense in depth.

## Cookie and authenticated-browser safety

- Prefer the user-controlled `articlex auth ft` browser flow or a `0600` Netscape cookie file.
- Never commit browser profiles, cookie files, `.env` files, or raw Cookie headers.
- Cookie files retain Netscape domain, path, expiry, and `Secure` attributes; explicit cookie paths are validated before cache lookup.
- Authenticated retrievals bypass both the ordinary cache and the evidence archive, preventing results from crossing cookie files, accounts, or browser-profile contexts.
- Authenticated browser profiles are publisher-specific. Chromium pins the exact article hostname to a validated public address, blocks cross-host HTTP(S) subresources, and rejects non-public destinations before dispatch.
- Third-party providers use a separate cookie-free HTTP client.
- A browser profile can contain highly sensitive session material. Keep `ARTICLEX_HOME` on encrypted local storage and do not sync it to Git.

## Local evidence archive

Directly fetched public full representations may be retained in `$ARTICLEX_HOME/evidence`; third-party reader/proxy, cookie-authenticated, and browser-authenticated results are excluded. Snapshot files and URL indexes are private (`0600`), directories are private (`0700`), and the feature has no network listener. The archive is not a public mirror and must not be synced to a public repository. Use `--no-evidence-archive` to bypass it completely.

## Third-party disclosure

Default fallback providers receive the original article URL. Use `--no-third-party` when URLs themselves are sensitive.

Third-party services have independent terms, privacy practices, availability, and rate limits. `articlex` does not assert that a provider may lawfully return every requested article; users remain responsible for their access rights and use.

## Content boundaries

`articlex` is a retrieval and normalization tool. It does not automate CAPTCHA solving, credential theft, account/session abuse, or hard-authentication bypass. It rejects detected paywall shells and security challenges rather than representing them as complete articles.

## Supported versions

Security fixes are applied to the latest version on the default branch.
