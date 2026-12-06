CC ?= cc
PKG_CONFIG ?= pkg-config
HAVE_LAYER_SHELL ?= 0
OUT ?= crossfeed-widget

PACKAGES := gtk4 webkitgtk-6.0
ifeq ($(HAVE_LAYER_SHELL),1)
# Link layer-shell before anything that might load libwayland-client.
PACKAGES := gtk4-layer-shell-0 wayland-client $(PACKAGES)
CPPFLAGS += -DHAVE_LAYER_SHELL=1
endif

.PHONY: all
all:
	$(CC) $(CPPFLAGS) $(CFLAGS) -std=c11 -Wall -Wextra \
		$$($(PKG_CONFIG) --cflags $(PACKAGES)) crossfeed-widget.c -o "$(OUT)" \
		$(LDFLAGS) $$($(PKG_CONFIG) --libs $(PACKAGES))
