/**
 * IR0 Kernel — Core system software
 * Copyright (C) 2026  Iván Rodriguez
 *
 * This file is part of the IR0 Operating System.
 * Distributed under the terms of the GNU General Public License v3.0.
 * See the LICENSE file in the project root for full license information.
 *
 * File: ir0_keymap.c
 * Description: layout switch through the Linux KDGKBENT/KDSKBENT console
 * ioctls + /etc/keymap persistence.
 */

/* SPDX-License-Identifier: GPL-3.0-only */

#include "ir0_keymap.h"

#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#include <sys/ioctl.h>

/* Linux console keymap ABI (linux/kd.h, linux/keyboard.h). */
#define KD_GKBENT	0x4B46
#define KD_SKBENT	0x4B47
#define KD_NORMTAB	0
#define KD_SHIFTTAB	1
#define KD_NR_KEYS	64
#define KD_HOLE		0x0200
#define KD_KT_LATIN	0
#define KD_KT_LETTER	11
/* Keycode whose symbol tells the layouts apart: '-' (us) / '\'' (latam). */
#define KD_PROBE_KEY	12

struct kd_kbentry
{
	unsigned char kb_table;
	unsigned char kb_index;
	unsigned short kb_value;
};

/* Printable keys by keycode; 0 keeps the console default (function keys...). */
static const char layout_keys[2][2][KD_NR_KEYS] = {
	[IR0_KBD_LAYOUT_US] = {
		"\0\0" "1234567890-=\0\0" "qwertyuiop[]\0\0" "as"
		"dfghjkl;'`\0\\" "zxcvbnm,./\0*\0 ",
		"\0\0" "!@#$%^&*()_+\0\0" "QWERTYUIOP{}\0\0" "AS"
		"DFGHJKL:\"~\0|" "ZXCVBNM<>?\0*\0 ",
	},
	[IR0_KBD_LAYOUT_LATAM] = {
		"\0\0" "1234567890'\0\0\0" "qwertyuiop\0+\0\0" "as"
		"dfghjkl\0{|\0}" "zxcvbnm,.-\0*\0 ",
		"\0\0" "!\"#$%&/()=?\0\0\0" "QWERTYUIOP\0*\0\0" "AS"
		"DFGHJKL\0[\0\0]" "ZXCVBNM;:_\0*\0 ",
	},
};

static int console_open(void)
{
	int fd;

	fd = open("/dev/tty0", O_RDWR | O_NOCTTY);
	if (fd < 0)
		fd = open("/dev/console", O_RDWR | O_NOCTTY);
	/* Unprivileged readers still hold the console as their controlling tty. */
	if (fd < 0)
		fd = dup(STDIN_FILENO);
	return fd;
}

static unsigned short kd_symbol(char ch)
{
	if ((ch >= 'a' && ch <= 'z') || (ch >= 'A' && ch <= 'Z'))
		return (unsigned short)((KD_KT_LETTER << 8) | (unsigned char)ch);
	return (unsigned short)((KD_KT_LATIN << 8) | (unsigned char)ch);
}

const char *ir0_keymap_name(int layout)
{
	if (layout == IR0_KBD_LAYOUT_LATAM)
		return "latam";
	if (layout == IR0_KBD_LAYOUT_US)
		return "us";
	return "unknown";
}

int ir0_keymap_parse(const char *s)
{
	char buf[32];
	size_t n;

	if (!s)
		return -1;
	while (*s && isspace((unsigned char)*s))
		s++;
	n = 0;
	while (s[n] && !isspace((unsigned char)s[n]) && n + 1 < sizeof(buf))
	{
		buf[n] = (char)tolower((unsigned char)s[n]);
		n++;
	}
	buf[n] = '\0';
	if (n == 0)
		return -1;
	if (strcmp(buf, "us") == 0 || strcmp(buf, "0") == 0)
		return IR0_KBD_LAYOUT_US;
	if (strcmp(buf, "latam") == 0 || strcmp(buf, "la") == 0 ||
	    strcmp(buf, "es") == 0 || strcmp(buf, "1") == 0)
		return IR0_KBD_LAYOUT_LATAM;
	return -1;
}

int ir0_keymap_get(void)
{
	struct kd_kbentry ent;
	int fd;
	int rc;

	fd = console_open();
	if (fd < 0)
		return -1;
	ent.kb_table = KD_NORMTAB;
	ent.kb_index = KD_PROBE_KEY;
	ent.kb_value = 0;
	rc = ioctl(fd, KD_GKBENT, &ent);
	close(fd);
	if (rc != 0)
		return -1;
	if (ent.kb_value == kd_symbol(layout_keys[IR0_KBD_LAYOUT_US][KD_NORMTAB][KD_PROBE_KEY]))
		return IR0_KBD_LAYOUT_US;
	if (ent.kb_value == kd_symbol(layout_keys[IR0_KBD_LAYOUT_LATAM][KD_NORMTAB][KD_PROBE_KEY]))
		return IR0_KBD_LAYOUT_LATAM;
	errno = EINVAL;
	return -1;
}

int ir0_keymap_set(int layout)
{
	struct kd_kbentry ent;
	unsigned int table;
	unsigned int key;
	int fd;
	int err;

	if (layout != IR0_KBD_LAYOUT_US && layout != IR0_KBD_LAYOUT_LATAM)
	{
		errno = EINVAL;
		return -1;
	}
	fd = console_open();
	if (fd < 0)
		return -1;
	for (table = KD_NORMTAB; table <= KD_SHIFTTAB; table++)
	{
		for (key = 0; key < KD_NR_KEYS; key++)
		{
			char ch = layout_keys[layout][table][key];

			if (ch == '\0')
				continue;
			ent.kb_table = (unsigned char)table;
			ent.kb_index = (unsigned char)key;
			ent.kb_value = kd_symbol(ch);
			if (ioctl(fd, KD_SKBENT, &ent) != 0)
			{
				err = errno;
				close(fd);
				errno = err;
				return -1;
			}
		}
	}
	close(fd);
	return 0;
}

int ir0_keymap_apply_file(const char *path)
{
	char line[64];
	FILE *f;
	int layout;

	if (!path)
		path = IR0_KEYMAP_FILE;
	f = fopen(path, "r");
	if (!f)
		return 1;
	if (!fgets(line, sizeof(line), f))
	{
		fclose(f);
		return -1;
	}
	fclose(f);
	layout = ir0_keymap_parse(line);
	if (layout < 0)
		return -1;
	if (ir0_keymap_set(layout) != 0)
		return -1;
	return 0;
}

int ir0_keymap_write_file(const char *path, int layout)
{
	const char *name;
	char tmp[sizeof(IR0_KEYMAP_FILE) + 8];
	int fd;
	ssize_t n;
	size_t len;

	if (!path)
		path = IR0_KEYMAP_FILE;
	name = ir0_keymap_name(layout);
	if (strcmp(name, "unknown") == 0)
	{
		errno = EINVAL;
		return -1;
	}
	snprintf(tmp, sizeof(tmp), "%s.tmp", path);
	fd = open(tmp, O_WRONLY | O_CREAT | O_TRUNC, 0644);
	if (fd < 0)
		return -1;
	len = strlen(name);
	n = write(fd, name, len);
	if (n == (ssize_t)len)
		n = write(fd, "\n", 1);
	if (close(fd) != 0 || n != 1)
	{
		(void)unlink(tmp);
		return -1;
	}
	if (rename(tmp, path) != 0)
	{
		(void)unlink(tmp);
		return -1;
	}
	return 0;
}
