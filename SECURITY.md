# Security policy

## Supported versions

Only the latest release receives fixes. Update through the Home Assistant Marketplace before you report a problem.

## Reporting a vulnerability

Please **don't open a public issue** for a security problem. Use GitHub's private reporting instead:
open the repository's *Security* tab and choose *Report a vulnerability*. If that is not available, open a
public issue that only says you want to report a security problem, without any details, and a private way
to talk will be arranged.

Useful to include: the version of the integration and of Home Assistant, what you found, and how to
reproduce it. This is a hobby project without a dedicated team, so an answer can take a while.

## What is sensitive in this integration

There is no API key: OVapi is open. What needs care:

- **Locations.** The positions of tracked persons and devices are only used inside Home Assistant, to decide
  whether someone is near a stop. They are never sent anywhere. The diagnostics redact all coordinates,
  addresses and person entities.
- **The stops you follow.** Their TPC codes are sent to OVapi, and they say where you travel. The connection
  to OVapi is always verified (see *Privacy and security* in the [documentation](docs/DOCUMENTATION.md#privacy-and-security));
  a certificate that fails the check stops all requests and shows a repair issue.
- **Places you type** in the stop search are sent to the Dutch PDOK address service, only while you search.

## When you report an issue or share logs

- Check logs and diagnostics before you attach them, even though the integration redacts locations itself.
  Stop names and line numbers stay visible and can say where you live or work.
- Don't post screenshots of the Home Assistant map with your home or persons on it.
