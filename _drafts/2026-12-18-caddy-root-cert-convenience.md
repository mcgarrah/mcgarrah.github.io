---
title: "Trusting a Caddy Root Certificate Because I Am Tired of the Warning"
layout: post
categories: [technical, homelab]
tags: [caddy, tls, certificates, security, windows, chrome, reverse-proxy, dns, homelab]
excerpt: "I imported a Caddy internal CA root into Windows to make a browser warning go away. It works, it is a bad habit, and here is why I am doing it anyway for a few more weeks."
description: "Why Caddy's internal CA certificates seem to change every few hours, why trusting the root is the only import that sticks, the security cost of doing it, and the DNS and real-certificate plan that replaces it."
date: 2026-12-18
last_modified_at: 2026-12-18
---

My Caddy reverse proxy serves the homelab web interfaces over HTTPS on an IP address. Every few hours my browser decided the certificate was untrustworthy again, and every time I clicked through the warning I told myself it was the last time.

This week I stopped clicking and imported the root certificate into Windows. It works. It is also the kind of shortcut I would send back in a design review, so this post is the review I owe myself.

<!-- excerpt-end -->

## Why the certificate keeps changing

Caddy's internal CA is behaving as designed. I had assumed something was broken, so I looked at what the proxy was serving:

| Certificate | Lifetime | How often it changes |
|---|---|---|
| Leaf, for the IP address | 12 hours | About every 8 hours, when Caddy renews it |
| Intermediate | 7 days | Weekly |
| Root | About 10 years | Not in my lifetime as a lab |

My first import was the leaf, the certificate the browser showed me for the IP address. A leaf that lives 12 hours is trusted for about 12 hours. Then Caddy renews it, the new one is signed by the same intermediate but is a different certificate, and the warning returns. The same thing happens to an imported intermediate within a week.

Only the root is stable. Trust the root and every leaf Caddy ever signs validates, no matter how often it rotates. That is the lesson, and it took me longer than I would like to admit.

## The import

On the Windows 11 machine, with the root copied off the proxy container:

```
PS C:\Users\mcgarrah> certutil -addstore -f Root C:\Users\mcgarrah\Downloads\caddy-root.crt
Root "Trusted Root Certification Authorities"
Signature matches Public Key
Certificate "Caddy Local Authority - 2025 ECC Root" added to store.
CertUtil: -addstore command completed successfully.
```

Chrome on Windows uses the operating system store, so the one import covered the browser too. The warning went away, and so did my irritation.

## What I just agreed to

That command added a certificate authority to the machine-wide store, because I did not pass `-user`. Anything that CA's key signs is now trusted by every browser and application on that PC, for any name, not just my lab. I checked the root's extensions: it has no name constraints. It is a general-purpose CA that happens to belong to me.

So the real asset is a private key sitting in a directory on an LXC container. If that key leaks, whoever has it can impersonate any website to this laptop. It also lives in whatever backs up that container. Three things reduce the risk, and none removes it:

- The key never leaves the proxy container, and I copied only the public `root.crt`.
- The trust exists on one machine, not across every device I own.
- I intend to remove it as soon as real certificates replace it, not leave it for the ten years printed in the certificate.

Having sat through enough risk-acceptance reviews, I know what I just did: I accepted a bounded risk in exchange for convenience. The honest version includes writing it down, which is part of why this post exists.

## Why I did not do this properly first

The proper fix is real names and real certificates. Services get names under `home.mcgarrah.org`, such as `proxmox.home.mcgarrah.org` and `grafana.home.mcgarrah.org`, and the Caddy front page lives at `https://home.mcgarrah.org`. Certificates for those names come from a public CA, so no client needs a custom root at all.

That needs internal DNS and DHCP to hand out the names, and that work is stalled. The design is Technitium with DNS and DHCP pushed to every client, including the networks at the far end of the site-to-site VPN between Raleigh and the beach house. The primary runs in a Proxmox LXC. Each site gets a Dell Wyse 3040 as a local secondary: a zone replica of the primary, and the DHCP server that replaces the consumer Wi-Fi routers' built-in DHCP. A second Wyse per site is planned after that, for DHCP failover and subnet routing. The aim is that losing the cluster, or the tunnel between the houses, does not take name resolution or address leases down with it.

Today only the primary exists. No secondary is running yet, and DHCP is still handled by the routers.

None of that is a weekend project. DNS and DHCP are the services every other service depends on, so a mistake in them breaks everything at once, and the failover has to be tested rather than assumed. It needs careful planning, and I would rather it arrive late and boring than quickly and clever. The reasons it has not arrived yet are mundane:

- **Network hardware.** The DNS and DHCP design depends on network hardware upgrades that are still in progress, and I would rather build it once on the final network than twice.
- **Time on site.** The Raleigh house is the data center, and a physical change there means being at the house.
- **The Wyse 3040 upgrades.** The small edge units need their Debian 13 migration before they can carry more duties.
- **UPS and NUT.** The cluster has lost power six times since September. Power protection with the Wyse units as NUT controllers moved to the front of the line.
- **An executive MBA.** The business law course took most of my spare evenings this term.
- **A day job.** It happens in daylight, which is when the data center is open to me.

None of that is a complaint. It is a prioritization, and DNS names rank below keeping the cluster up through a wind storm.

## What replaces this

When I get a break, the plan is:

1. Technitium secondaries on the Wyse 3040 at each site, then DHCP moved onto them, serving the `home.mcgarrah.org` names to both houses over the VPN.
2. Certificates from a public CA using the DNS-01 challenge, which proves ownership of the domain through a DNS record, so nothing on the LAN is exposed to the internet. The domain's DNS is now hosted at Porkbun, which has an API, so this is unblocked. One snag: the Caddy build on the proxy has no DNS challenge module, so it needs a custom build with one for Porkbun, or a separate certificate client.
3. A wildcard certificate for `*.home.mcgarrah.org`. Public certificates are logged in Certificate Transparency, so one per service would publish every internal service name. A wildcard publishes one line.
4. Removing the Caddy root from the Windows store as soon as the real certificates are in place.

I have not built any of this yet. The DNS-01 approach is the one I expect to use, and I will write it up once it works on my network.

## The point

The warning was the system telling me the truth: that certificate was not trusted. I silenced it by widening what my laptop trusts. That is a fair trade for a lab I control and a few weeks, and a bad trade as a habit.

If you are doing the same, import only the root, import it for your user rather than the whole machine if you can, and decide when you will remove it. The tidy fix is names and real certificates, and mine are on the list.
