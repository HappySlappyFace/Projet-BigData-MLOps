# The payloads are hostile on purpose (fork bomb, memory hog, network probes). They must
# only ever run inside the microVM, never be collected by pytest on the host.
collect_ignore_glob = ["payloads/*"]
