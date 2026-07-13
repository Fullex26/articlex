# Security policy

## Reporting

Report vulnerabilities privately to the repository owner. Do not include session cookies, publisher credentials, full browser profiles, or copyrighted article bodies in GitHub issues.

## URL and network safety

`articlex` accepts untrusted URLs, so it:

- permits only HTTP(S);
- rejects credentials embedded in URLs;
- rejects localhost and non-public IP ranges;
- resolves hostnames before requests;
- revalidates every redirect target;
- bounds redirects, response size, timeouts, and retries.

DNS resolution and connection establishment are separate operations in the current HTTP stack. Deployments processing adversarial URLs at service scale should add network-level egress controls as a second SSRF boundary.

## Cookie and authenticated-browser safety

- Prefer the user-controlled `articlex auth ft` browser flow or a `0600` Netscape cookie file.
- Never commit browser profiles, cookie files, `.env` files, or raw Cookie headers.
- Raw publisher Cookie headers are attached only to the original direct request host and removed on cross-origin redirects.
- Third-party providers never receive the raw Cookie header.
- A browser profile can contain highly sensitive session material. Keep `ARTICLEX_HOME` on encrypted local storage and do not sync it to Git.

## Third-party disclosure

Default fallback providers receive the original article URL. Use `--no-third-party` when URLs themselves are sensitive.

Third-party services have independent terms, privacy practices, availability, and rate limits. `articlex` does not assert that a provider may lawfully return every requested article; users remain responsible for their access rights and use.

## Content boundaries

`articlex` is a retrieval and normalization tool. It does not automate CAPTCHA solving, credential theft, account/session abuse, or hard-authentication bypass. It rejects detected paywall shells and security challenges rather than representing them as complete articles.

## Supported versions

Security fixes are applied to the latest version on the default branch.
