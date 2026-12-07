# Egress proxy for sandbox VMs: HTTPS CONNECT to an allowlist of hosts, nothing else.
FROM alpine:3.25
RUN apk add --no-cache tinyproxy=1.11.3-r0
COPY tinyproxy.conf allowlist /etc/tinyproxy/
USER tinyproxy
EXPOSE 3128
ENTRYPOINT ["tinyproxy", "-d", "-c", "/etc/tinyproxy/tinyproxy.conf"]
