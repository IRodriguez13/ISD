# SPDX-License-Identifier: GPL-3.0-only
# A registry userland (userlands/<name>/build.sh) builds the ext2 root image
# itself. Its stamp names the desktop, so changing DESKTOP rebuilds; editing
# the entry, the shared fastfetch configuration or the ISA facts does too.

ISD_USERLAND ?=
ISD_DESKTOP  ?= none
STAMP_USERLAND := $(STAMP_DIR)/images/$(PROFILE)-$(ISD_DESKTOP).userland
# One image per desktop: choosing another leaves this one as it was.
USERLAND_DISK  := $(IMAGE_DIR)/$(ISD_DESKTOP).ext2.img
USERLAND_INPUTS := $(if $(ISD_USERLAND),$(shell find userlands/$(ISD_USERLAND) -type f)) \
	$(wildcard rootfs/base/etc/xdg/fastfetch/config.jsonc) \
	packages/arch/$(ARCH)/arch.conf

image-userland: $(STAMP_USERLAND)

$(STAMP_USERLAND): $(USERLAND_INPUTS) scripts/stamp-run.sh
	@test -n "$(ISD_USERLAND)" || { echo "✗ image-userland needs ISD_USERLAND" >&2; exit 2; }
	@mkdir -p "$(IMAGE_DIR)"
	@scripts/stamp-run.sh $@ -- userlands/$(ISD_USERLAND)/build.sh \
		"$(ARCH)" "$(ISD_DESKTOP)" "$(USERLAND_DISK)"
