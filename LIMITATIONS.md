# Limitations

What this platform does not solve today. It is split into limits that come from the design (accepted trade-offs for a home setup) and gaps that can be closed.

## Design limits

- **One site.** Every machine lives in the same place. Losing the site leaves the cloud copy and the offline disk, not a running platform.
- **The NAS is the single point of failure.** It holds the primary restic repository, the backup server datastore, the shared storage of the cluster and the repository clone the Docker hosts read their compose files from. If it is down, the services that depend on it are down too.
- **One router, one firewall.** OPNsense runs as a single VM with no failover. Proxmox management sits outside it on purpose, so the hosts stay reachable while it is down.
- **No high availability.** Three Proxmox nodes give quorum, not automatic failover: moving a container after a node dies is a manual restore.
- **No restore as one unit.** VMs and containers, data, host configuration and secrets come back from different tools and in a specific order. A recovery is a runbook, not a button.
- **The off-site copy mirrors the local repository.** A damaged or deleted local repository would be synced to the cloud. The offline disk covers that case, with data that can be months old.

## Gaps that can be closed

- **Most `.env` files are not in the repository.** Only some services have an encrypted `sops.env`; the rest are recovered from backups.
- **Automated deployment covers only a list of services.** Each host pulls `main` and applies the listed ones; the rest, including the services with large databases or a shared VPN network, are updated by hand. A nightly check reports what differs from `main`, but not every service can be compared.
- **Security policy has exceptions.** CI rejects privileged containers, Docker socket mounts and missing memory limits, except for the documented cases; folders that are not deployed are not checked.
- **Read-only Docker access is still sensitive.** Services that only need to read go through a socket proxy that blocks writes (the dashboard has its own, which also allows starting and stopping containers), but they can still read every container's environment variables and logs. The Beszel agent and cAdvisor still reach the socket directly.
- **Hardening is partial.** Memory limits and `no-new-privileges` are set on most services; healthchecks are still missing on many.
- **Recovery is only partly rehearsed.** A container restore has been timed and a partial cloud restore has worked; a full rebuild from nothing has not been run end to end.
- **Ansible does not cover everything.** It prepares Docker hosts and monitoring. It does not restore data, and some settings (NAS, firewall, switch) are made in their web interfaces.
- **Image updates are not merged automatically.** Renovate opens a pull request with a Trivy comparison and a person merges it.
- **OS packages are not patched automatically.** Pending security updates and reboots raise an alert; applying them is manual.
