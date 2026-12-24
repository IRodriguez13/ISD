/**
 * IR0 Kernel — Core system software
 * Copyright (C) 2026  Iván Rodriguez
 *
 * This file is part of the IR0 Operating System.
 * Distributed under the terms of the GNU General Public License v3.0.
 * See the LICENSE file in the project root for full license information.
 *
 * File: runit_stage1.c
 * Description: runit stage1 — fsck, firstboot, optional recovery handoff.
 */

/* SPDX-License-Identifier: GPL-3.0-only */

#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

#include "ir0_smoke_tag.h"

static int cmdline_has_recovery(void)
{
	FILE *f;
	char buf[256];

	f = fopen("/proc/cmdline", "r");
	if (!f)
		return 0;
	if (!fgets(buf, sizeof(buf), f))
	{
		fclose(f);
		return 0;
	}
	fclose(f);
	return strstr(buf, "ir0.recovery=1") != NULL;
}

static void run_helper(const char *path)
{
	pid_t pid;
	int status;

	pid = fork();
	if (pid < 0)
		return;
	if (pid == 0)
	{
		char *const argv[] = { (char *)path, NULL };

		execv(path, argv);
		_exit(127);
	}
	(void)waitpid(pid, &status, 0);
}

/* Linux rc: the swap areas /etc/fstab lists (swapon -a). */
static void swapon_all(void)
{
	pid_t pid;
	int status;

	pid = fork();
	if (pid < 0)
		return;
	if (pid == 0)
	{
		char *const argv[] = { "swapon", "-a", NULL };

		execvp(argv[0], argv);
		_exit(127);
	}
	(void)waitpid(pid, &status, 0);
}

/* Non-interactive firstboot only — wizard runs later on the console TTY. */
static void run_firstboot_early(void)
{
	pid_t pid;
	int status;

	pid = fork();
	if (pid < 0)
		return;
	if (pid == 0)
	{
		char *const argv[] = { "/sbin/ir0-firstboot", "--early", NULL };

		execv(argv[0], argv);
		_exit(127);
	}
	(void)waitpid(pid, &status, 0);
}

static int want_fsck(void)
{
	/* Skip unconditional fsck when the profile opts out. */
	return access("/etc/ir0-skip-fsck", F_OK) != 0;
}

/*
 * Host IR0 tree via virtio-9p (QEMU mount_tag=dennis). Must run as root
 * in stage1 — login shells are non-root and mount(2) returns EPERM.
 */
static void try_mount_dennis_src(void)
{
	if (access("/heart/dennis/src", F_OK) != 0)
		return;
	if (mount("dennis", "/heart/dennis/src", "9p", 0, NULL) == 0)
		ir0_smoke_tag("DENNIS_9P_MOUNT_OK\n");
	else
		ir0_smoke_tag("DENNIS_9P_MOUNT_SKIP\n");
}

/*
 * The kernel's filesystems, as any Linux init mounts them before the first
 * service: Linux mounts only devtmpfs itself (CONFIG_DEVTMPFS_MOUNT), and
 * the X server finds the framebuffer through sysfs. A filesystem already
 * there (the kernel or an initramfs mounted it) is left as it is.
 */
static void mount_kernel_fs(void)
{
	static const struct
	{
		const char *source;
		const char *target;
		const char *type;
		const char *data;
		const char *probe; /* present once it is mounted */
	} fs[] = {
		{ "proc", "/proc", "proc", NULL, "/proc/self" },
		{ "sysfs", "/sys", "sysfs", NULL, "/sys/class" },
		{ "devtmpfs", "/dev", "devtmpfs", "mode=0755", "/dev/null" },
		{ "devpts", "/dev/pts", "devpts", "mode=0620,ptmxmode=0666",
		  "/dev/pts/ptmx" },
		{ "tmpfs", "/dev/shm", "tmpfs", "mode=1777", NULL },
	};
	struct stat st;
	size_t i;

	for (i = 0; i < sizeof(fs) / sizeof(fs[0]); i++)
	{
		if (fs[i].probe && stat(fs[i].probe, &st) == 0)
			continue;
		(void)mkdir(fs[i].target, 0755);
		if (mount(fs[i].source, fs[i].target, fs[i].type, MS_NOSUID,
			  fs[i].data) != 0)
			fprintf(stderr, "stage1: mount %s on %s failed\n",
				fs[i].type, fs[i].target);
	}
}

/*
 * Keep transient Unix lock/socket names off the persistent MINIX v1 root.
 * Besides being disposable by definition, tmpfs supports modern NAME_MAX;
 * Xau lock names legitimately exceed MINIX v1's historical 14-byte limit.
 */
static void mount_runtime_tmp(void)
{
	if (mount("tmpfs", "/tmp", "tmpfs", 0, "mode=1777") == 0)
	{
		(void)chmod("/tmp", 01777);
		ir0_smoke_tag("RUNTIME_TMPFS_OK\n");
		return;
	}

	/* The image builder provides a safe persistent fallback. */
	(void)chmod("/tmp", 01777);
	ir0_smoke_tag("RUNTIME_TMPFS_FALLBACK\n");
}

/*
 * /run is a tmpfs, as on Linux (FHS 3.0): daemons keep their sockets and
 * pid files there and expect it empty at each boot. The directories the
 * image ships under /run are made again on the new mount.
 */
static void mount_runtime_run(void)
{
	if (mount("tmpfs", "/run", "tmpfs", 0, "mode=0755") != 0)
	{
		ir0_smoke_tag("RUNTIME_RUN_TMPFS_FALLBACK\n");
		return;
	}
	(void)mkdir("/run/doas", 0700);
	ir0_smoke_tag("RUNTIME_RUN_TMPFS_OK\n");
}

/*
 * The X socket and ICE directories are made by root at boot, sticky and
 * world-writable (Linux tmpfiles.d x11.conf): an X server or session
 * manager run by a user may not create them itself.
 */
static void make_runtime_dirs(void)
{
	static const char *const dirs[] = { "/tmp/.X11-unix", "/tmp/.ICE-unix" };
	size_t i;

	for (i = 0; i < sizeof(dirs) / sizeof(dirs[0]); i++)
	{
		(void)mkdir(dirs[i], 01777);
		(void)chmod(dirs[i], 01777);
	}
}

/*
 * /etc/machine-id names this installation (D-Bus, session tools). Made
 * once from a random UUID, 32 hex digits as systemd-machine-id-setup.
 */
static void ensure_machine_id(void)
{
	char uuid[40];
	char id[34];
	size_t n = 0;
	ssize_t len;
	int fd;

	if (access("/etc/machine-id", F_OK) == 0)
		return;
	fd = open("/proc/sys/kernel/random/uuid", O_RDONLY);
	if (fd < 0)
		return;
	len = read(fd, uuid, sizeof(uuid) - 1);
	close(fd);
	for (ssize_t i = 0; i < len && n < 32; i++)
	{
		if (uuid[i] != '-' && uuid[i] != '\n')
			id[n++] = uuid[i];
	}
	if (n != 32)
		return;
	id[n++] = '\n';
	fd = open("/etc/machine-id", O_WRONLY | O_CREAT | O_EXCL, 0444);
	if (fd < 0)
		return;
	if (write(fd, id, n) != (ssize_t)n)
		(void)unlink("/etc/machine-id");
	close(fd);
}

static void mount_persistent_home(void)
{
	if (access("/etc/ir0-home", F_OK) != 0)
		return;
	(void)mkdir("/home", 0755);
	if (mount("/dev/hdb", "/home", "ext2", 0, NULL) == 0)
	{
		ir0_smoke_tag("EXT2_HOME_MOUNT_OK\n");
		return;
	}
	ir0_smoke_tag("EXT2_HOME_MOUNT_FAIL\n");
}

int main(void)
{
	char *const argv2[] = { "/etc/runit/2", NULL };
	char *const argv_rec[] = { "/sbin/ir0-recovery", NULL };

	mount_kernel_fs();
	if (want_fsck())
		run_helper("/sbin/fsck.ir0");
	mount_runtime_tmp();
	mount_runtime_run();
	make_runtime_dirs();
	ensure_machine_id();
	mount_persistent_home();
	run_firstboot_early();
	swapon_all();
	try_mount_dennis_src();

	ir0_smoke_tag("RUNIT_STAGE1_OK\n");

	if (cmdline_has_recovery())
	{
		ir0_smoke_tag("RECOVERY_BOOT_SELECTED\n");
		execv("/sbin/ir0-recovery", argv_rec);
		ir0_smoke_tag("RECOVERY_HANDOFF_FAIL\n");
		return 111;
	}

	execv("/etc/runit/2", argv2);
	ir0_smoke_tag("RUNIT_STAGE1_EXEC_FAIL\n");
	return 111;
}
