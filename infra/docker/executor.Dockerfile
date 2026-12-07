# RepoInsight sandbox executor: Firecracker + guest kernel + guest root filesystem.
#
# Build context: repository root.  `docker compose --profile sandbox build executor`.
# Every downloaded artifact is pinned and checksum-verified. Classic-builder compatible
# (no BuildKit-only syntax).

# --- Guest root filesystem contents (what runs inside the microVM) -------------------
FROM python:3.12-slim-bookworm AS guest
RUN apt-get update \
    && apt-get install -y --no-install-recommends socat iproute2 \
    && rm -rf /var/lib/apt/lists/*
# Test tooling available to every analysed project (venvs use --system-site-packages).
# pip >= 25.1 for `--group` (PEP 735 dependency groups, used for test deps).
RUN pip install --no-cache-dir pip==26.3 pytest==9.2.0 pytest-cov==7.1.0
RUN useradd --uid 1000 --create-home --shell /usr/sbin/nologin runner
COPY sandbox/guest/init.py /opt/sandbox/init.py
RUN chmod 0755 /opt/sandbox/init.py \
    # Archive the filesystem with ownership; /proc, /sys, /dev are recreated empty.
    && tar --one-file-system -cpf /rootfs.tar \
        --exclude=./rootfs.tar --exclude=./proc --exclude=./sys --exclude=./dev -C / .

# --- Guest root filesystem image (read-only ext4) ------------------------------------
FROM debian:bookworm-slim AS rootfs
RUN apt-get update \
    && apt-get install -y --no-install-recommends e2fsprogs \
    && rm -rf /var/lib/apt/lists/*
COPY --from=guest /rootfs.tar /rootfs.tar
RUN mkdir /rootfs \
    && tar -xpf /rootfs.tar -C /rootfs && rm /rootfs.tar \
    && mkdir -p /rootfs/proc /rootfs/sys /rootfs/dev /rootfs/tmp /rootfs/work \
    && : > /rootfs/etc/resolv.conf && : > /rootfs/etc/hosts \
    && size_mb=$(( $(du -sm /rootfs | cut -f1) * 12 / 10 + 32 )) \
    && mke2fs -q -t ext4 -L sandbox-root -d /rootfs /rootfs.ext4 "${size_mb}M" \
    && e2fsck -fn /rootfs.ext4

# --- Firecracker and the guest kernel ------------------------------------------------
FROM debian:bookworm-slim AS artifacts
ARG FIRECRACKER_VERSION=v1.18.0
ARG FIRECRACKER_SHA256=1ac8eec866dd5eea14efecf6323e22b23eea24054545338a5b34bc5bca6623cd
# Firecracker CI guest kernel (6.1 LTS); config has virtio-blk, vsock and ext4 built in.
ARG KERNEL_URL=https://s3.amazonaws.com/spec.ccfc.min/firecracker-ci/20261202-5d68cf7f7993-0/x86_64/vmlinux-6.1.188
ARG KERNEL_SHA256=ac04d058115f86026dc74018f3c9593eb05a0344f5c25c88e445b2e72b937832
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*
RUN curl -fsSLo /tmp/fc.tgz \
      "https://github.com/firecracker-microvm/firecracker/releases/download/${FIRECRACKER_VERSION}/firecracker-${FIRECRACKER_VERSION}-x86_64.tgz" \
    && echo "${FIRECRACKER_SHA256}  /tmp/fc.tgz" | sha256sum -c - \
    && tar -xzf /tmp/fc.tgz -C /tmp \
    && install -m 0755 \
      "/tmp/release-${FIRECRACKER_VERSION}-x86_64/firecracker-${FIRECRACKER_VERSION}-x86_64" \
      /firecracker \
    && curl -fsSLo /vmlinux "${KERNEL_URL}" \
    && echo "${KERNEL_SHA256}  /vmlinux" | sha256sum -c -

# --- Runtime ----------------------------------------------------------------------------
FROM python:3.12-slim-bookworm
RUN apt-get update \
    && apt-get install -y --no-install-recommends e2fsprogs \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 999 executor \
    && useradd --system --uid 999 --gid 999 --no-create-home executor
COPY --from=artifacts /firecracker /usr/local/bin/firecracker
COPY --from=artifacts /vmlinux /opt/sandbox/vmlinux
COPY --from=rootfs /rootfs.ext4 /opt/sandbox/rootfs.ext4
COPY sandbox/host/executor.py /opt/executor/executor.py
# Same uid as the worker (999) so both can use the shared spool volume.
USER executor
ENTRYPOINT ["python3", "-I", "/opt/executor/executor.py"]
