# Each game is a ZGAL program (<game>/<game>.zgal, or a scene's <system>/<scene>/<scene>.zgal,
# importing its system's PPU, e.g. nes/nes.zgal), built with the wrapper's rules (zgal.mk) into
# build/<game>/<game>, with its memory dumps (the assets directory beside its .zgal file) beside it.
#   make                     - build every game
#   make test                - capture each game's frames and compare them with tests/approved
#   make approve-screenshots - accept the frames captured by the last run
#   make web                 - build every game for the web into build/web/<game>: serve it and open
#                              <game>.zgal.html, or run it headless under Node
#   make test-web            - capture each game's frames on the web, under Node, and compare them
#                              with tests/approved
#   make test-scripts        - test the screenshot comparer, the test scripts and the pre-push hook
#                              (no GPU; separate from make test)
#   make test-tools          - test the dump tools (tools/dump, Racket and Python) and the
#                              animations' (tools/animation, Python); not part of make test

# Compiler: clang, the one the wrapper is tested with (Apple's c++ on macOS, clang++ on Linux),
# unless CXX is given in the environment or on the command line (make CXX=g++). make's built-in
# default, or none under make -R, counts as not given.
ifneq ($(filter default undefined,$(origin CXX)),)
CXX = $(if $(filter Darwin,$(ZGAL_OS)),c++,clang++)
endif

# The Vulkan wrapper and ZGAL (git submodule); ZGAL_ROOT=<path> builds with another checkout
ZGAL_ROOT ?= external/zgal

# The platform's include and library paths (the Vulkan SDK's, GLFW's, GLM's) come from zgal.mk's
# ZGAL_CFLAGS and ZGAL_LDFLAGS
CFLAGS = -std=c++20
CXXFLAGS = $(CFLAGS)
LDFLAGS =
LDLIBS = -lvulkan

OUT = build

include $(ZGAL_ROOT)/zgal.mk

# The games: each system lists its own in <system>/games.mk (GAMES += ...)
GAMES :=
include $(sort $(wildcard */games.mk))

# $(call game-source,<game>): the game's .zgal file, at the top level or in its system's directory
game-source = $(or $(firstword $(wildcard $(1)/$(1).zgal */$(1)/$(1).zgal)),$(error No $(1)/$(1).zgal or <system>/$(1)/$(1).zgal for the game $(1)))

$(foreach game,$(GAMES),$(eval $(call zgal-program,$(call game-source,$(game)),$(OUT)/$(game),$(game),-lglfw)))

all: $(foreach game,$(GAMES),$(OUT)/$(game)/$(game))

# For the web (WebGPU): the same games, compiled to TypeScript and WGSL and built to JavaScript
$(foreach game,$(GAMES),$(eval $(call zgal-web-program,$(call game-source,$(game)),$(OUT)/web/$(game))))

web: $(foreach game,$(GAMES),$(OUT)/web/$(game))

.DEFAULT_GOAL := all

# ---------------------------------------------------------------------------
# Screenshot tests: each game's frames (CAPTURE_FRAMES, one game frame per frame), headless with
# validation, compared with tests/approved/<game>/<frame>.png
# ---------------------------------------------------------------------------
CAPTURE_FRAMES = 1,2,3,4,8,16,60,120
RECEIVED = $(OUT)/screenshots

$(OUT)/compare_screenshots: tests/compare_screenshots.cpp
	@mkdir -p $(dir $@)
	$(CXX) -o $@ $< $(CFLAGS) $(ZGAL_CFLAGS)

# The program that draws the Genesis tests' cases (tests/genesis/planes_test.py, sprites_test.py and
# animation_test.py)
GENESIS_TEST = tests/genesis/genesis_planes.zgal
$(eval $(call zgal-program,$(GENESIS_TEST),$(OUT)/genesis_planes,genesis_planes))
$(eval $(call zgal-web-program,$(GENESIS_TEST),$(OUT)/web/genesis_planes))

# And the PC Engine tests' (tests/pce/background_test.py, sprites_test.py and animation_test.py)
PCE_TEST = tests/pce/pce_background.zgal
$(eval $(call zgal-program,$(PCE_TEST),$(OUT)/pce_background,pce_background))
$(eval $(call zgal-web-program,$(PCE_TEST),$(OUT)/web/pce_background))

# And the Super Nintendo's (tests/snes/backgrounds_test.py and sprites_test.py)
SNES_TEST = tests/snes/snes_backgrounds.zgal
$(eval $(call zgal-program,$(SNES_TEST),$(OUT)/snes_backgrounds,snes_backgrounds))
$(eval $(call zgal-web-program,$(SNES_TEST),$(OUT)/web/snes_backgrounds))

# Runs every test even if one fails
test: all $(OUT)/compare_screenshots $(OUT)/genesis_planes/genesis_planes $(OUT)/pce_background/pce_background \
		$(OUT)/snes_backgrounds/snes_backgrounds
	@status=0; \
	tests/genesis/planes_test.py $(OUT)/compare_screenshots native || status=1; \
	tests/genesis/sprites_test.py $(OUT)/compare_screenshots native || status=1; \
	tests/genesis/animation_test.py $(OUT)/compare_screenshots native || status=1; \
	tests/pce/background_test.py $(OUT)/compare_screenshots native || status=1; \
	tests/pce/sprites_test.py $(OUT)/compare_screenshots native || status=1; \
	tests/pce/animation_test.py $(OUT)/compare_screenshots native || status=1; \
	tests/snes/backgrounds_test.py $(OUT)/compare_screenshots native || status=1; \
	tests/snes/sprites_test.py $(OUT)/compare_screenshots native || status=1; \
	tests/snes/animation_test.py $(OUT)/compare_screenshots native || status=1; \
	tests/run_screenshot_tests.sh $(OUT)/compare_screenshots $(RECEIVED) $(CAPTURE_FRAMES) native $(GAMES) || status=1; \
	exit $$status

# The web builds' frames, under Node with Dawn, against the same approved screenshots
test-web: web $(OUT)/compare_screenshots $(OUT)/web/genesis_planes $(OUT)/web/pce_background \
		$(OUT)/web/snes_backgrounds
	@status=0; \
	tests/genesis/planes_test.py $(OUT)/compare_screenshots web || status=1; \
	tests/genesis/sprites_test.py $(OUT)/compare_screenshots web || status=1; \
	tests/genesis/animation_test.py $(OUT)/compare_screenshots web || status=1; \
	tests/pce/background_test.py $(OUT)/compare_screenshots web || status=1; \
	tests/pce/sprites_test.py $(OUT)/compare_screenshots web || status=1; \
	tests/pce/animation_test.py $(OUT)/compare_screenshots web || status=1; \
	tests/snes/backgrounds_test.py $(OUT)/compare_screenshots web || status=1; \
	tests/snes/sprites_test.py $(OUT)/compare_screenshots web || status=1; \
	tests/snes/animation_test.py $(OUT)/compare_screenshots web || status=1; \
	tests/run_screenshot_tests.sh $(OUT)/compare_screenshots $(OUT)/screenshots-web $(CAPTURE_FRAMES) web $(GAMES) || status=1; \
	exit $$status

approve-screenshots:
	@for game in $(GAMES); do \
		mkdir -p tests/approved/$$game; \
		for image in $(RECEIVED)/$$game/*.png; do \
			case $$image in *.diff.png) continue;; esac; \
			cp $$image tests/approved/$$game/ && echo "Approved $$game/$$(basename $$image)"; \
		done; \
	done

# The dump and animation tools' tests, which need only Racket (see tools/dump/genesis.md) and Python 3
test-tools:
	raco test tools/dump
	python3 tools/dump/test/check-scene-test.py
	python3 tools/dump/test/import-scene-test.py
	python3 tools/animation/test/import-animation-test.py

# The screenshot comparer's, the test scripts' and the pre-push hook's own tests, with stand-in games
test-scripts: $(OUT)/compare_screenshots
	tests/compare_screenshots_test.py $(OUT)/compare_screenshots
	tests/run_screenshot_tests_test.sh
	tests/pre_push_hook_test.sh

.PHONY: all clean test approve-screenshots web test-web test-tools test-scripts

clean:
	rm -rf $(OUT)
