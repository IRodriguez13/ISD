# SPDX-License-Identifier: GPL-3.0-only
#
# ISD — IR0 Software Distribution (stamp-based builder).
#
#   make                         # fast help
#   make isd                     # desktop root image (x86-64)
#   make arm minimal             # aarch64 minimal root image
#   make x86-64 desktop plan     # inspect an exact build
#   make menuconfig              # interactive custom composition
#
# Kernel tree is only used for UAPI export and MINIX/ISO adapters.

SHELL := /bin/bash
.DEFAULT_GOAL := help

# CDPATH makes Bash's `cd` print the selected directory.  ISD scripts capture
# canonical paths with command substitutions, so never leak a host CDPATH into
# a build recipe or rootfs/image tool.
unexport CDPATH

IR0_ROOT ?= $(abspath $(CURDIR)/../IR0)
DISK_MB  ?= 200
HOME_DISK_MB ?= 64
# menuconfig persists the user-facing target selection here.  Command-line
# selectors remain an automation escape hatch, but normal builds do not need
# PROFILE= or ARCH= variables.
ISD_SELECTION_FILE := $(CURDIR)/.isd/selection.mk
-include $(ISD_SELECTION_FILE)
PROFILE  ?= desktop
ARCH     ?= x86_64
# The outer graph and each package's recursive build have separate budgets.
# Keep the inner budget conservative: independent packages are parallelized by
# the top-level graph, while a single package never multiplies that pressure.
# Explicit values remain available for CI/large builders, but normal users do
# not need to remember a -j or ISD_JOBS flag.
ISD_JOBS ?= 1
ISD_BUILD_JOBS ?= auto

include mk/cli.mk
include mk/targets.mk
include mk/userland.mk

# Choose a bounded outer concurrency from the host instead of guessing a
# workstation size.  A package build can temporarily use roughly 512--768 MiB
# (X11 and toolchain packages more), so reserve about 1 GiB per worker and
# never exceed four workers.  An explicit -j in MAKEFLAGS always wins.
ifneq ($(ISD_NEEDS_TOOLCHAIN),0)
ifeq ($(ISD_BUILD_JOBS),auto)
ISD_HOST_CPUS := $(shell nproc 2>/dev/null || getconf _NPROCESSORS_ONLN 2>/dev/null || echo 1)
ISD_HOST_MEM_MB := $(shell awk '/MemAvailable:/ {print int($$2/1024); exit}' /proc/meminfo 2>/dev/null || echo 1024)
ISD_MEM_JOBS := $(shell j=$(ISD_HOST_MEM_MB); [ "$$j" -gt 0 ] || j=1024; j=$$((j/1024)); [ "$$j" -gt 0 ] || j=1; echo "$$j")
ISD_AUTO_BUILD_JOBS := $(shell j=$(ISD_HOST_CPUS); m=$(ISD_MEM_JOBS); [ "$$j" -lt "$$m" ] && n=$$j || n=$$m; [ "$$n" -gt 4 ] && n=4; [ "$$n" -gt 0 ] || n=1; echo "$$n")
ISD_BUILD_JOBS := $(ISD_AUTO_BUILD_JOBS)
endif
ifneq ($(findstring j,$(MAKEFLAGS)),j)
MAKEFLAGS += -j$(ISD_BUILD_JOBS)
endif
endif

# Ensure out/ exists before toolchain stamp generation.
# Do not mkdir at parse time — it breaks IR0 release-check-clean fresh guard.
ifeq ($(origin CC),default)
  CC :=
endif

ifeq ($(ISD_NEEDS_PATHS),1)
include mk/paths.mk
endif
ifeq ($(ISD_NEEDS_TOOLCHAIN),1)
include mk/toolchain.mk
endif

# Resolved set: core ∪ profile packages.txt ∪ profile-local config. Pure UI
# targets must not pay the package-graph cost before curses can even draw.
ifeq ($(ISD_NEEDS_RESOLUTION),0)
  RESOLVED_PACKAGES :=
else
  RESOLVED_PACKAGES := $(shell PROFILE=$(PROFILE) ISD_CONFIG="$(ISD_CONFIG)" \
		bash $(CURDIR)/scripts/resolve-packages.sh)
  ifeq ($(strip $(RESOLVED_PACKAGES)),)
    $(error resolve-packages.sh failed or returned empty for PROFILE=$(PROFILE))
  endif
endif

PKG_STAMPS := $(addprefix $(STAMP_PACKAGES)/,$(RESOLVED_PACKAGES))

# Overlay discovery is needed only by the rootfs graph.  Keeping the find out
# of help/configuration targets avoids a recursive filesystem walk before a
# TUI can start, while preserving the exact stamp inputs for image builds.
ifeq ($(ISD_NEEDS_PATHS),1)
ROOTFS_FIND_DIRS := rootfs/base rootfs/etc rootfs/root \
	profiles/$(PROFILE) rootfs/arch/$(ARCH) rootfs/local
ROOTFS_INPUTS := \
	scripts/stage-rootfs.sh \
	profiles/$(PROFILE)/profile.conf \
	profiles/$(PROFILE)/packages.txt \
	profiles/$(PROFILE)/services.txt \
	profiles/$(PROFILE)/applets.txt \
	$(ISD_CONFIG) \
	$(wildcard .isdconfig.d/$(PROFILE)) \
	$(wildcard dyn/$(PROFILE).order) scripts/stage-dyn.sh \
	$(if $(wildcard dyn/$(PROFILE).order),$(wildcard \
		packages/*/dyn/*/.isd-dyn-version toolchain/*/.stamp-gcc)) \
	$(shell find $(ROOTFS_FIND_DIRS) -type f 2>/dev/null)
else
ROOTFS_FIND_DIRS :=
ROOTFS_INPUTS :=
endif

.PHONY: all fetch headers build build-packages build-services build-tests \
	disk rootfs rootfs-tree rootfs-manifest rootfs-tar image-minix image-ext2-root image \
	image-root-busybox image-userland \
	profiles-check toolchain-check elf-audit uapi-audit personal-data-check \
	package-catalog-check \
	rootfs-check linux-baseline-check release-check distclean help \
	check-ir0-interface isd-contracts isd-verify-rootfs \
	compat-links isd-defconfig isdconfig validate-config resolve-packages \
	plan \
	print-artifacts print-artifacts-mk update-machine image-ext2-home \
	run studio doctor \
	ai-dev-rules-install isd clear targets $(ISD_DEPRECATED_NAMES) \
	$(ISD_SELECTOR_GOALS) \
	$(addprefix build-,$(RESOLVED_PACKAGES)) packages

all: isd

# One command produces the filesystem artifact selected by the profile.
isd: image-root

# Public semantic build command.  Keep build-packages as the internal/package
# graph target; users asking to "build" expect the bootable distro image.
build: image-root

# Boot the last selected profile through the sibling IR0 tree.  The manifest
# and selection file provide the arguments; users do not need Make variables.
# A desktop opens a window, with the memory and CPUs it wants.
# An image of Debian that is there boots as it is, whatever changed in ISD: it
# holds its user's files, and only `make build` replaces it.
run:
	@test -x "$(IR0_ROOT)/scripts/run_qemu.sh" || { echo "✗ IR0 run helper missing: $(IR0_ROOT)" >&2; exit 1; }
	@set -- $$(PROFILE=$(PROFILE) ISD_CONFIG="$(ISD_CONFIG)" python3 scripts/isdconfig.py \
		--profile $(PROFILE) userland) && test -n "$$1"; \
	mode=console; \
	if [ "$${2:-none}" != none ]; then \
		mode=gui; export IR0_MEM="$${IR0_MEM:-4G}" QEMU_SMP="$${QEMU_SMP:-4}"; \
	fi; \
	[ "$$1" = busybox ] || export DISK="$${DISK:-$(IMAGE_DIR)/$${2:-none}.ext2.img}"; \
	if [ "$$1" = busybox ] || [ ! -f "$$DISK" ]; then \
		$(MAKE) -s image-root ARCH="$(ARCH)" PROFILE="$(PROFILE)" || exit 1; \
	fi; \
	IR0_ISD_ROOT="$(CURDIR)" ARCH="$(ARCH)" PROFILE="$(PROFILE)" \
		"$(IR0_ROOT)/scripts/run_qemu.sh" "$$mode"

# One bootable disk image from the catalog of editions, in a window (PyQt6 or
# PyQt5). python3 -m studio.cli does the same from a terminal.
studio:
	@IR0_ROOT="$(IR0_ROOT)" python3 -m studio.gui

doctor:
	@chmod +x scripts/doctor.sh
	@IR0_ROOT="$(IR0_ROOT)" ARCH="$(ARCH)" PROFILE="$(PROFILE)" scripts/doctor.sh

# Selectors are modifiers, not build variants.  With no explicit action they
# resolve to `isd`, so both `make arm minimal` and `make x86-64 desktop` work.
ifeq ($(ISD_IMPLICIT_ISD),1)
$(ISD_SELECTOR_GOALS): isd
endif
$(ISD_SELECTOR_GOALS):
	@:

help:
	@echo "ISD — IR0 userspace builder"
	@echo ""
	@echo "  make                         show this help (no probes)"
	@echo "  make menuconfig              choose and persist ISA/profile/packages"
	@echo "  make build                   build the selected bootable distro image"
	@echo "  make run                     boot the selected image in IR0/QEMU"
	@echo "  make studio                  pick a Debian system by its picture, get a bootable disk image"
	@echo "  make doctor                  check host tools and package availability"
	@echo "  make clean                   remove regenerable outputs"
	@echo ""
	@echo "Selectors combine with any target: one ISA and one profile."
	@echo "  ISA:      $(ISD_ARCHES) (aliases: $(filter-out $(ISD_ARCHES),$(ISD_ARCH_ALIASES)))"
	@echo "  Profiles: $(sort $(ISD_PROFILE_ALIASES)) (default desktop)"
	@$(foreach g,$(ISD_HELP_GROUPS),echo ""; echo "$(ISD_HELP_TITLE.$(g)):"; \
		$(foreach t,$(ISD_TARGETS.$(g)),printf '  %-22s %s\n' '$(t)' '$(ISD_HELP.$(t))';))
	@echo ""
	@echo "Each build is isolated under out/<arch>/ and sysroot/<arch>/; package"
	@echo "recipes and downloads remain shared, read-only inputs."

check-ir0-interface:
	@chmod +x scripts/check-ir0-interface.sh scripts/ir0-public-tool.sh
	@IR0_ROOT="$(IR0_ROOT)" scripts/check-ir0-interface.sh

isd-contracts:
	@chmod +x tests/contracts/run.sh
	@IR0_ROOT="$(IR0_ROOT)" ./tests/contracts/run.sh

isd-verify-rootfs: rootfs-tree personal-data-check rootfs-check rootfs-manifest
	@chmod +x scripts/verify-profile-rootfs.sh
	@PROFILE=$(PROFILE) ARCH=$(ARCH) scripts/verify-profile-rootfs.sh "$(ROOTFS_DIR)"

linux-baseline-check: rootfs-tree rootfs-check
	@chmod +x scripts/linux-baseline-check.sh
	@ARCH=$(ARCH) PROFILE=$(PROFILE) scripts/linux-baseline-check.sh "$(ROOTFS_DIR)"
isd-defconfig:
	@chmod +x scripts/isdconfig.py
	@PROFILE=$(PROFILE) python3 scripts/isdconfig.py defconfig

# Interactive: keep stdin/stdout as the caller's TTY (no /dev/null redirect).
isdconfig:
	@chmod +x scripts/isdconfig.py
	@PROFILE=$(PROFILE) python3 scripts/isdconfig.py menu
	@mkdir -p "$(dir $(ISD_SELECTION_FILE))"
	@printf 'PROFILE := %s\nARCH := %s\nISD_CONFIG := %s\n' \
		"$(PROFILE)" "$(ARCH)" "$(CURDIR)/.isdconfig.d/$(PROFILE)" >"$(ISD_SELECTION_FILE)"

# Familiar alias for the full-screen, sectioned package selector.
menuconfig: isdconfig

# The configurator is the free-form distro composer. Named profiles remain
# available to build/test, but users should not need to know this internal name.
isdconfig menuconfig: PROFILE := custom

validate-config:
	@chmod +x scripts/isdconfig.py scripts/resolve-packages.sh
	@PROFILE=$(PROFILE) ISD_CONFIG="$(ISD_CONFIG)" python3 scripts/isdconfig.py --profile $(PROFILE) defconfig
	@PROFILE=$(PROFILE) ISD_CONFIG="$(ISD_CONFIG)" python3 scripts/isdconfig.py --profile $(PROFILE) validate
	@PROFILE=$(PROFILE) ISD_CONFIG="$(ISD_CONFIG)" bash scripts/resolve-packages.sh >/dev/null

resolve-packages:
	@chmod +x scripts/resolve-packages.sh
	@PROFILE=$(PROFILE) ISD_CONFIG="$(ISD_CONFIG)" scripts/resolve-packages.sh

# Immutable resolver output. Does not fetch, compile, or pack.
plan:
	@chmod +x scripts/isdconfig.py scripts/isdctl scripts/resolve-packages.sh
	@PROFILE=$(PROFILE) ARCH=$(ARCH) ISD_CONFIG="$(ISD_CONFIG)" python3 scripts/isdconfig.py \
		--profile $(PROFILE) plan

print-artifacts:
	@chmod +x scripts/print-artifacts.sh
	@ARCH=$(ARCH) PROFILE=$(PROFILE) scripts/print-artifacts.sh

print-artifacts-mk:
	@ARCH=$(ARCH) PROFILE=$(PROFILE) scripts/print-artifacts.sh | sed \
		-e 's/^ROOT_DISK=/ROOT_DISK:=/' \
		-e 's/^ROOT_DISK_EXT2=/ROOT_DISK_EXT2:=/' \
		-e 's/^HOME_DISK=/HOME_DISK:=/' \
		-e 's/^ROOTFS=/ROOTFS:=/' \
		-e 's/^ROOTFS_STAMP=/ROOTFS_STAMP:=/' \
		-e 's/^REQUIRES_HOME_DISK=/REQUIRES_HOME_DISK:=/' \
		-e 's/^ROOTFS_PACK=/ROOTFS_PACK:=/' \
		-e 's/^ROOT_FS=/ROOT_FS:=/' \
		-e 's/^VARIANT_ID=/VARIANT_ID:=/' \
		-e 's/^ARCH=/ARCH:=/' \
		-e 's/^PROFILE=/PROFILE:=/'

update-machine:
	@chmod +x scripts/update-machine.sh scripts/ir0-public-tool.sh
	@IR0_ROOT="$(IR0_ROOT)" ARCH="$(ARCH)" PROFILE="$(PROFILE)" \
		MACHINE_DIR="$(MACHINE_DIR)" scripts/update-machine.sh

# --- stamps: toolchain / UAPI ------------------------------------------------

$(STAMP_TOOLCHAIN): scripts/toolchain.sh scripts/stamp-run.sh \
		scripts/arch-policy.sh packages/arch/$(ARCH)/arch.conf
	@chmod +x scripts/stamp-run.sh scripts/toolchain.sh
	@scripts/stamp-run.sh $@ -- bash -c 'ARCH=$(ARCH) source scripts/toolchain.sh && \
		echo "  TC      $$CC" && $$CC --version | head -1'

# The stamp is keyed on the content of the headers IR0 exports for this ISA:
# the key file is rewritten only when that content changes, which then
# re-runs the install (and what depends on it) instead of reusing a stale tree.
UAPI_SRC_FP := $(STAMP_DIR)/uapi/src.fp

$(UAPI_SRC_FP): FORCE
	@mkdir -p $(dir $@)
	@fp="$$(bash -c 'source scripts/arch-policy.sh; isd_arch_load "$$(isd_arch_canonical $(ARCH))"; \
		scripts/uapi-fingerprint.sh "$(IR0_ROOT)" "$$ISD_ARCH_IR0_GOAL"' 2>/dev/null || echo none)"; \
	[ "$$(cat $@ 2>/dev/null)" = "$$fp" ] || printf '%s\n' "$$fp" > $@

FORCE:

$(STAMP_UAPI): $(STAMP_TOOLCHAIN) $(UAPI_SRC_FP) scripts/install-uapi.sh scripts/uapi-fingerprint.sh scripts/stamp-run.sh
	@chmod +x scripts/install-uapi.sh scripts/uapi-fingerprint.sh scripts/stamp-run.sh
	@scripts/stamp-run.sh $@ -- env IR0_ROOT="$(IR0_ROOT)" \
		IR0_UAPI_TARBALL="$(IR0_UAPI_TARBALL)" \
		IR0_UAPI_SYSROOT="$(IR0_UAPI_SYSROOT)" \
		scripts/install-uapi.sh
	@echo "✓ headers (UAPI stamp $@)"

headers: $(STAMP_UAPI)

fetch:
	@chmod +x scripts/fetch-package.sh scripts/resolve-packages.sh
	@set -e; pkgs="$$(PROFILE=$(PROFILE) ISD_CONFIG="$(ISD_CONFIG)" scripts/resolve-packages.sh)"; \
	for p in $$pkgs; do scripts/fetch-package.sh "$$p"; done

# --- packages: rebuild on toolchain changes; UAPI is order-only --------------
# Recipes may compile against the exported IR0 UAPI (BusyBox, X11), so it must
# exist before any package builds.  A header re-export must not rebuild every
# package by mtime: VARIANT_ID carries the UAPI fingerprint instead.

build-packages: validate-config $(PKG_STAMPS)

$(STAMP_PACKAGES)/%: $(STAMP_TOOLCHAIN) packages/%/build.sh scripts/stamp-run.sh \
		scripts/toolchain.sh scripts/package-lock.sh | $(STAMP_UAPI)
	@chmod +x packages/$*/build.sh scripts/toolchain.sh scripts/stamp-run.sh scripts/package-lock.sh
	@mkdir -p "$(STAMP_PACKAGES)" "$(PRODUCT_OUT)"
	@scripts/stamp-run.sh $@ -- bash -c ' \
		status=$$(ARCH=$(ARCH) bash -c "source scripts/toolchain.sh && toolchain_pkg_status $*"); \
		echo "  PKG     $* [$$status] ARCH=$(ARCH)"; \
		case "$$status" in \
			unsupported) echo "✗ $* unsupported on ARCH=$(ARCH)"; exit 1 ;; \
			blocked-by-package|blocked-by-kernel-ABI) \
				echo "✗ $* requested but $$status"; exit 1 ;; \
		esac; \
		scripts/package-lock.sh "$(CURDIR)/packages/$*/.build.lock" -- env \
		ARCH=$(ARCH) CC="$(CC)" MUSL_CC="$(CC)" PRODUCT_OUT="$(PRODUCT_OUT)" \
		OUT="$(PRODUCT_OUT)" SYSROOT="$(SYSROOT)" \
		ISD_JOBS="$(ISD_JOBS)" \
		packages/$*/build.sh'

# Build order.  packages/<pkg>/package.conf DEPENDS is the single source of
# every edge (scripts/package-deps.sh); a recipe consumes only the staged
# prefixes of its declared dependencies, and explicit edges keep parallel
# profile builds deterministic.
$(foreach e,$(shell scripts/package-deps.sh $(RESOLVED_PACKAGES)),\
	$(eval $(STAMP_PACKAGES)/$(firstword $(subst :, ,$(e))): \
		$(addprefix $(STAMP_PACKAGES)/,$(wordlist 2,999,$(subst :, ,$(e))))))

$(addprefix build-,$(RESOLVED_PACKAGES)): build-%: $(STAMP_PACKAGES)/%
	@true

# --- services: toolchain + UAPI ----------------------------------------------

$(STAMP_SERVICES): $(STAMP_TOOLCHAIN) $(STAMP_UAPI) scripts/build-services.sh \
		$(wildcard services/*.c) $(wildcard lib/*.c) \
		scripts/stamp-run.sh
	@chmod +x scripts/build-services.sh scripts/stamp-run.sh
	@mkdir -p "$(dir $@)" "$(PRODUCT_OUT)" "$(SMOKE_OUT)"
	@scripts/stamp-run.sh $@ -- env ARCH=$(ARCH) CC="$(CC)" MUSL_CC="$(CC)" \
		PRODUCT_OUT="$(PRODUCT_OUT)" SMOKE_OUT="$(SMOKE_OUT)" \
		SYSROOT="$(SYSROOT)" \
		scripts/build-services.sh product

build-services: $(STAMP_SERVICES)

# Package-only graph retained for CI and recipe development.  The public
# `build` target above produces the bootable image.
packages: build-packages build-services compat-links

build-tests: $(STAMP_TOOLCHAIN) $(STAMP_UAPI)
	@chmod +x scripts/build-services.sh
	@ARCH=$(ARCH) CC="$(CC)" MUSL_CC="$(CC)" PRODUCT_OUT="$(PRODUCT_OUT)" \
		SMOKE_OUT="$(SMOKE_OUT)" TESTS_OUT="$(TESTS_OUT)" SYSROOT="$(SYSROOT)" \
		scripts/build-services.sh smoke
	@$(MAKE) -s -C tests/host run

# Architecture-local compatibility links.  Do not create ambiguous out/bin or
# out/product aliases: a parallel arm/x86-64 build must never change what a
# host-side smoke uses.
compat-links: build-packages build-services
	@mkdir -p "$(OUT_ARCH)" "$(SMOKE_OUT)" "$(TESTS_OUT)"
	@# Trees from before variant-scoped products kept a real out/<arch>/product.
	@if [ -d "$(OUT_ARCH)/product" ] && [ ! -L "$(OUT_ARCH)/product" ]; then \
		rm -rf "$(OUT_ARCH)/product"; fi
	@ln -sfn "$(PRODUCT_OUT)/busybox-full" "$(OUT_ARCH)/busybox-full"
	@ln -sfn "$(PRODUCT_OUT)/busybox-auth" "$(OUT_ARCH)/busybox-auth"
	@ln -sfn "$(PRODUCT_OUT)/bin" "$(OUT_ARCH)/bin"
	@ln -sfn "$(PRODUCT_OUT)/stage-bin" "$(OUT_ARCH)/stage-bin"
	@ln -sfn "$(SMOKE_OUT)" "$(OUT_ARCH)/smoke"
	@ln -sfn "$(PRODUCT_OUT)" "$(OUT_ARCH)/product"

toolchain-check: $(STAMP_TOOLCHAIN)
	@chmod +x scripts/toolchain.sh
	@ARCH=$(ARCH) bash -c 'source scripts/toolchain.sh && \
		echo "ARCH=$$ARCH TARGET_TRIPLE=$$TARGET_TRIPLE"; \
		echo "CC=$$CC"; $$CC --version | head -1; \
		echo "READELF=$$READELF"; \
		echo "✓ toolchain-check OK"'

elf-audit: compat-links
	@chmod +x scripts/elf-audit.sh
	@ARCH=$(ARCH) READELF="$(READELF)" PRODUCT_OUT="$(PRODUCT_OUT)" \
		scripts/elf-audit.sh

uapi-audit: $(STAMP_UAPI)
	@chmod +x scripts/uapi-audit.sh
	@IR0_UAPI_SYSROOT="$(IR0_UAPI_SYSROOT)" scripts/uapi-audit.sh

personal-data-check:
	@chmod +x scripts/personal-data-check.sh
	@PROFILE=$(PROFILE) ARCH=$(ARCH) ROOTFS_OUT="$(ROOTFS_OUT)" \
		scripts/personal-data-check.sh

profiles-check: compat-links
	@chmod +x scripts/profiles-check.sh
	@ARCH="$(ARCH)" PRODUCT_OUT="$(PRODUCT_OUT)" scripts/profiles-check.sh

# Recipes deliberately remain at packages/<name>/ so source/dist caches and
# stamp paths stay stable.  The catalog gives the configurator and developers
# a checked semantic grouping without turning a directory move into a rebuild.
package-catalog-check:
	@python3 scripts/check-package-catalog.py

# --- rootfs / image ----------------------------------------------------------

# stage-rootfs.sh is a prerequisite: editing the installer must restage the
# image, otherwise a newly installed binary silently never reaches the disk.
$(STAMP_ROOTFS): $(PKG_STAMPS) $(STAMP_SERVICES) $(STAMP_UAPI) \
		$(ROOTFS_INPUTS) scripts/stage-rootfs.sh scripts/stamp-run.sh
	@chmod +x scripts/stage-rootfs.sh scripts/stamp-run.sh
	@mkdir -p "$(ROOTFS_DIR)" "$(dir $@)"
	@scripts/stamp-run.sh $@ -- env IR0_ROOT="$(IR0_ROOT)" \
		IR0_PRODUCT_PROFILE="$(PROFILE)" ARCH="$(ARCH)" \
		PRODUCT_OUT="$(PRODUCT_OUT)" ROOTFS_OUT="$(ROOTFS_OUT)" \
		IR0_GUEST_MANDOC_DIR="$(IR0_GUEST_MANDOC_DIR)" \
		ISD_PACKAGES_MANIFEST="$(RESOLVED_PACKAGES)" \
		ISD_CONFIG="$(ISD_CONFIG)" \
		bash -c 'scripts/stage-rootfs.sh "$$1" && scripts/stage-dyn.sh "$$2" "$$1"' \
		stage "$(ROOTFS_DIR)" "$(PROFILE)"

rootfs-tree: $(STAMP_ROOTFS)

rootfs-manifest: rootfs-tree
	@chmod +x scripts/rootfs-manifest.sh
	@scripts/rootfs-manifest.sh "$(ROOTFS_DIR)" \
		"$(ROOTFS_DIR).manifest"

rootfs-tar: rootfs-manifest
	@tar --sort=name --owner=0 --group=0 --numeric-owner \
		--mtime="@$${SOURCE_DATE_EPOCH:-0}" \
		-C "$(ROOTFS_DIR)" -cf "$(ROOTFS_DIR).tar" .
	@echo "✓ rootfs-tar $(ROOTFS_DIR).tar"

$(DISK): | check-ir0-interface
	@mkdir -p $(dir $(DISK))
	@echo "  DISK    $(DISK) ($(DISK_MB)M MINIX)"
	@dd if=/dev/zero of=$(DISK) bs=1M count=$(DISK_MB) status=none
	@INJECT=$$(bash scripts/ir0-public-tool.sh "$(IR0_ROOT)" ir0-minix-inject-path); \
		python3 "$$INJECT" --format-large $(DISK)

disk: $(DISK)

$(STAMP_IMAGE): $(STAMP_ROOTFS) $(DISK) scripts/pack-minix.sh scripts/stamp-run.sh \
		| check-ir0-interface
	@chmod +x scripts/pack-minix.sh scripts/stamp-run.sh
	@mkdir -p "$(dir $@)" "$(IMAGE_DIR)"
	@scripts/stamp-run.sh $@ -- env IR0_ROOT="$(IR0_ROOT)" ARCH="$(ARCH)" \
		PROFILE="$(PROFILE)" \
		scripts/pack-minix.sh "$(ROOTFS_DIR)" "$(DISK)"

# Primary image path: finished tree → MINIX adapter.
image-minix: $(STAMP_IMAGE)

# STO-1: host-built EXT2 root (parallel path; product default remains MINIX until STO-4).
image-ext2-root: $(STAMP_IMAGE_EXT2)

$(STAMP_IMAGE_EXT2): $(STAMP_ROOTFS) scripts/pack-ext2-root.sh \
		scripts/estimate-rootfs-ext2.sh scripts/stamp-run.sh
	@chmod +x scripts/pack-ext2-root.sh scripts/estimate-rootfs-ext2.sh
	@mkdir -p "$(dir $(STAMP_IMAGE_EXT2))" "$(IMAGE_DIR)"
	@scripts/stamp-run.sh $(STAMP_IMAGE_EXT2) -- \
		scripts/fs-image.sh populate ext2 "$(ROOTFS_DIR)" "$(DISK_EXT2)"

# Profile-selected root image (ROOT_FS=minix|ext2 in profile.conf or make ROOT_FS=…).
# The profile's userland makes the root image: BusyBox from ISD's packages
# below, any other from its registry entry (mk/userland.mk).
image-root:
	@set -- $$(PROFILE=$(PROFILE) ISD_CONFIG="$(ISD_CONFIG)" python3 scripts/isdconfig.py \
		--profile $(PROFILE) userland) && test -n "$$1"; \
	if [ -x "userlands/$$1/build.sh" ]; then \
		$(MAKE) -s image-userland ARCH="$(ARCH)" PROFILE="$(PROFILE)" \
			ISD_USERLAND="$$1" ISD_DESKTOP="$$2"; \
	else \
		$(MAKE) -s image-root-busybox ARCH="$(ARCH)" PROFILE="$(PROFILE)" IR0_ROOT="$(IR0_ROOT)"; \
	fi

image-root-busybox: $(STAMP_ROOTFS) scripts/fs-image.sh scripts/stamp-run.sh \
		scripts/root_fs_contract.json
	@chmod +x scripts/fs-image.sh scripts/fs-backends/*/*.sh 2>/dev/null || true
	@ROOT_FS="$${ROOT_FS:-$$(grep -E '^ROOT_FS=' profiles/$(PROFILE)/profile.conf 2>/dev/null | tail -1 | cut -d= -f2 || echo minix)}"; \
	ROOT_FS="$${ROOT_FS:-minix}"; \
	case "$$ROOT_FS" in minix) STAMP="$(STAMP_IMAGE)"; DISK="$(DISK)" ;; \
	ext2) STAMP="$(STAMP_IMAGE_EXT2)"; DISK="$(DISK_EXT2)" ;; \
	*) echo "✗ unknown ROOT_FS=$$ROOT_FS"; exit 2 ;; esac; \
	mkdir -p "$$(dirname "$$STAMP")" "$(IMAGE_DIR)"; \
	if [ "$$ROOT_FS" = minix ] && [ ! -f "$$DISK" ]; then \
		$(MAKE) -s disk ARCH="$(ARCH)" PROFILE="$(PROFILE)" IR0_ROOT="$(IR0_ROOT)"; \
	fi; \
	PROFILE="$(PROFILE)" ARCH="$(ARCH)" ISD_CONFIG="$(ISD_CONFIG)" \
	scripts/stamp-run.sh "$$STAMP" -- \
		scripts/fs-image.sh populate "$$ROOT_FS" "$(ROOTFS_DIR)" "$$DISK"

image-ext2-home:
	@mkdir -p "$(IMAGE_DIR)"
	@chmod +x scripts/create-ext2-home.sh
	@HOME_DISK_MB="$(HOME_DISK_MB)" scripts/create-ext2-home.sh \
		"$(IMAGE_DIR)/home.ext2.img"
	@$(MAKE) -s -C $(IR0_ROOT) kernel-x64-userspace.iso
	@echo "✓ image ready: $(IR0_ROOT)/kernel-x64-userspace.iso + $(DISK)"

rootfs-check: rootfs-tree personal-data-check
	@chmod +x scripts/rootfs-check.sh
	@PROFILE=$(PROFILE) ARCH=$(ARCH) READELF="$(READELF)" \
		scripts/rootfs-check.sh "$(ROOTFS_DIR)"

release-check: check-ir0-interface toolchain-check elf-audit uapi-audit profiles-check \
	isd-contracts isd-verify-rootfs linux-baseline-check
	@$(MAKE) -s -C tests/host run
	@echo "✓ release-check OK PROFILE=$(PROFILE) ARCH=$(ARCH)"

# Build artefacts only. Never delete packages/*/src or packages/*/dist.
# `clear`/`clean` deliberately affect one ISA; use distclean only when the
# sources themselves must be discarded.
clear:
	@rm -rf "$(OUT_ARCH)" "$(CURDIR)/sysroot/$(ARCH)"
	@echo "✓ clear ARCH=$(ARCH) (out/$(ARCH) + sysroot/$(ARCH) removed)"

# Drop unpacked sources too (re-fetch or re-unpack from dist/ next time).
# Downloaded tarballs under packages/*/dist are preserved.
distclean: clean
	@rm -rf packages/*/src
	@echo "✓ distclean ARCH=$(ARCH) (src/ removed; dist/ tarballs kept)"

ai-dev-rules-install:
	@python3 scripts/sync_ai_dev_rules.py install
