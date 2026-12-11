# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **cignal kernels as a source** -- `gen-dsp kernel.cignal.json -p clap,vst3,au,lv2,sc` wraps a kernel compiled by [cignal](https://github.com/shakfu/cignal) (`cignal build --manifest`). gen-dsp reads the manifest, header and C source; it imports neither cignal nor pydantic. The adapter (`gen_dsp.cignal`) implements `wrapper_*` over cignal's C ABI. It allocates the kernel struct, which cignal never does, and keeps the last parameter value set, since cignal has no getter. The kernel's `.c` is compiled as C beside the C++ adapter: it uses compound literals and `restrict`, which C++ rejects, so it cannot be included the way graph code is. Max is not supported (its wrapper passes double buffers), nor are the Makefile-based platforms.

  A test builds the LV2 and compares its output with the kernel run directly, built with the compiler and flags CMake used: they match bit for bit, with a parameter change mid-run. The VST3 matches too, once the expected run uses the value the template delivers: it converts normalized values to plain in float, so `revtime = 11` on [0.1, 60] arrives one ulp high.

- **cignal kernels as graph nodes** -- `rev = import "gigaverb.cignal.json"(in0=x, roomsize=room)` adds a kernel to a graph as a `CignalKernel` node, with `CignalOut` for outputs past the first (`rev.out1`). Where nothing feeds a kernel's output back to its input and its parameters are fixed for the block, the sample loop splits at the kernel, which runs once per 64-frame chunk. Elsewhere it runs one frame per call, and feedback through it has one sample of delay. Both rely on cignal's guarantee that block size does not change output, so cignal's ABI is unchanged; tests match the kernel run alone, and chunk calls against frame calls at five host block sizes, bit for bit. Per chunk, Gigaverb costs 15 ns/frame in a graph against 12.6 alone; per frame, 25 (with cignal's `control` skip; 130 before it). Nodes that share state stay in one stage of the split: delay and buffer readers and writers, a History with its input and readers, a GateRoute with its outputs. Splitting at every kernel unconditionally was the alternative; it would delay feedback through the kernel by a chunk. Syntax and limits are in `docs/graph/dsl.md`.

- **Design note for mdsp kernels as graph nodes** -- `docs/dev/mdsp-kernels.md` proposes an `MdspKernel` node, modelled on `CignalKernel`, for kernels from [mdsp](https://github.com/shakfu/mdsp). The note includes a prototype's findings: the kernels link without the Mojo runtime, match mdsp bit for bit, and give the same output at any block size. Nothing is implemented.

- **MIDI notes to cignal events (CLAP, LV2, VST3)** -- A kernel with events `note(pitch, velocity)` and `off(pitch)` gets MIDI note-on and note-off as those events, so it allocates its own voices; `--voices` is rejected for it. The wrapper interface has two optional hooks, `wrapper_note_on` and `wrapper_note_off`, declared and called under `WRAPPER_NOTE_EVENTS`; without the define, gen~ and graph projects compile as before. A test sends notes to the cignal synth's LV2 and VST3 and matches the kernel driven with the same events, bit for bit. AU's MIDI handling and other events (the synth's `hold` and `bend`) are not wired up; gen-dsp names the unreachable events per platform.

### Changed

- **CMake projects default to a Release build** -- AU, CLAP, LV2, Max and SuperCollider build files set no `CMAKE_BUILD_TYPE`, so a plain `cmake ..` compiled at `-O0`, for gen~ exports and graph projects alike; only VST3 and SSP defaulted to Release. Every single-config CMake build file now does, unless the user picks a build type. AUv3's Xcode generator is multi-config and unchanged.

- **Build files for graph and cignal projects moved to `gen_dsp.core.wrapper_build`**, which has no optional dependencies; `gen_dsp.graph.adapter` still exports `generate_graph_build_file`. `Platform.generate_from_graph` now writes the graph code and calls `Platform.generate_wrapped_project`, which the cignal path calls too. Its per-platform hook is `_write_wrapped_platform_files`, without the `graph` argument: only Web Audio read it, for the name the manifest also carries.

### Fixed

- **`select` treated a negative condition as false** -- It tested `cond > 0`, but `dsl.md` documents `cond != 0`, and gen~ `switch` takes `a` for negative conditions (Max 9 recording, `tests/graph/test_max_measured.py`). All four implementations now test `!= 0`.

- **Oscillators left [0, 1) at negative frequencies** -- The phase step wrapped only above 1, so a `phasor` at -12000 Hz output 0, -0.25, -0.5, ... instead of the documented 0..1 ramp. It now adds 1 below 0, as Max's `phasor~` does: 0, 0.75, 0.5, 0.25. This applies to `phasor`, `sinosc`, `triosc`, `sawosc` and `pulseosc`; `train` is unchanged. `coverage.md` now notes that gen `phasor` leads `Phasor` by one sample.

- **Control rate followed the host block size** -- The control-block counter restarted at every `perform()` call. With `control=64` and 48-sample host blocks, control nodes ran every 48 samples, and output depended on the host's block size. The counter and the control-rate values that audio-rate nodes read now persist in the state struct, and the simulator keeps them in `SimState`. A control-rate History is written back when its control block ends, which may be in a later call.

- **Graph SuperCollider UGens rendered silence** -- The graph path wrote no `.sc` class file, and its CMakeLists registered the UGen under the lowercase project name (`SC_UGEN_NAME=gigaverb`). sclang needs the class, which is capitalized (`Gigaverb`), so a SynthDef built from it named a unit scsynth did not have. The graph path now writes the class, and the name is capitalized as on the export path. The SC build tests did not catch it: the graph path had no SC validation.

- **AU build tests timed out under load** -- `auval -a` scans every installed component: 53 s on an idle machine, over 120 s during a full test run, which was the timeout. It is now 600 s.

- **AU build tests failed outside a GUI login session** -- A process outside the GUI (Aqua) launchd session cannot reach the per-user AudioComponentRegistrar. Under a detached terminal multiplexer, for example, `launchctl managername` reports `Background`. `auval` then lists only Apple's components and reports every installed bundle as not found. The AU build tests now skip validation, after building, when third-party components are installed but `auval -a` lists none; the skip reason names the session. The symptom decides the skip, not the session name, so a runner that reports `Background` but can reach the registrar still validates. With no third-party bundle installed, as on a clean CI runner, validation runs.

- **`GENLIB_USE_FLOAT32` redefined on 32-bit ARM** -- On `__arm__`, the export's `genlib_platform.h` defines `GENLIB_USE_FLOAT32` with no guard. Every build file also passes `-DGENLIB_USE_FLOAT32`, so SSP, Daisy and Circle builds warned on each genlib include. A new patch, `float32_guard`, wraps the header's define in `#ifndef`. It runs with the other patches and is skipped under `--no-patch`. Guarding the header in one place was chosen over editing about 20 platform templates to pass a matching empty define.

- **Stale counts in the docs** -- Counts in the README, `docs/graph/` and `docs/inputs_as_params.md` now match the code:
  - 58 node types (the docs said 45, 54 or 55);
  - 16 graph backends, all but AUv3 (they said 11, 14 or 17);
  - 17 platforms supporting `--inputs-as-params` (they said 15);
  - ~90% gen~ coverage (they said ~89%).

  `docs/graph/dsl.md` gains a "Node Sources" section listing where graph nodes come from: built-in types, other graphs, and cignal kernels.

## [0.6.1]

### Fixed

- **Node IDs could shadow compiler-generated locals** -- A node named `wt_len` beside a Buffer `wt` redeclared the buffer's length local inside the loop. `buf_read(wt, ...)` then clamped its index against the node's value, not the table length: a silent out-of-bounds read when they differ. `wavetable.gdsp` and `lofi_wavetable.gdsp` failed `-Wall -Werror` for this reason. Nodes named `n`, `i`, `sr`, `self`, `ins` or `outs` shadowed `perform()` locals the same way. Helpers could also clash with each other: Scale `sc` and Wrap `sc_out` both declared `_sc_out_range`, and History `osc_phase` duplicated SinOsc `osc`'s member `m_osc_phase`.

  Helper locals are now `_<id>_<suffix>` (e.g. `_wt_len`) with no `_` inside a suffix (`_outrange`), so each name has one decoding. History members are `h_<id>`; other members stay `m_<id>_<suffix>`. `compile_graph` rejects the six `perform()` names (a SampleRate node may be `sr`) and IDs starting with `_` unless they end in `_<digits>`, like the DSL's `_add_0`. A fixed namespace was chosen over a collision check, which would track 70 suffixes across the emitters. Compile tests add `-Wshadow` and build every shipped `.gdsp`; a test fails if a suffix gains an inner `_`.

- **Max SDK clone failures hid their cause** -- When cloning `max-sdk-base` failed, the `BuildError` told the user to check that git was installed and dropped git's output. The error now includes git's exit code and stderr, and says "git not found" only when git is missing.

## [0.5.0]

### Added

- **`compile_graph(graph, lang="c")` emits C99** -- `compile_graph_to_file` takes the same `lang` and writes `<name>.c`. C hosts, such as C99 Pd or Max externals, can call the graph's functions without an `extern "C"` wrapper or a C++ toolchain. The C and C++ outputs differ only in headers, `nullptr`, and a `typedef` for the state struct, so one emitter serves both. The default `lang="cpp"` output is unchanged. Every compile test now builds each graph as C++17 and as C99. `gen-dsp compile --lang c` exposes it on the CLI.

- **`compile_graph_header()` emits the C header for `lang="c"` output** -- It declares the opaque state type and every function inside `extern "C"`, so C++ hosts link against the C object. `compile_graph_to_file(..., lang="c")` and `gen-dsp compile --lang c -o DIR` write `<name>.h` beside `<name>.c`. Hosts such as xtgen no longer have to read the state type out of the C with a regex. The prototypes come from the same emitter as the definitions. Tests compile every graph with its header force-included and `-Wmissing-prototypes -Werror`, so the two cannot drift. The state typedef is now wrapped in an `#ifndef` guard, because C99 rejects a repeated typedef when a `.c` includes its own header.

- **`-p nice` generates a Rust crate for [nice-plug](https://codeberg.org/RustAudio/nice-plug)** -- The crate builds CLAP and VST3 bundles with `cargo xtask bundle`, and `--features gui` adds an egui editor with a slider per parameter. The gen~ code stays C++, compiled by `build.rs` with the `cc` crate. It sits behind a C ABI (`gen_ext_nice.cpp`) that `src/engine.rs` wraps as a safe `Engine`. So it works for gen~ exports and graphs alike, and Rust code can add MIDI handling or DSP around it. A native Rust emitter would have covered graphs only, since genlib is C++. Gen~ code with more inputs than outputs gets the extra inputs on an auxiliary port, because nice-plug's main buffer has the output's channel count. See [docs/backends/nice.md](docs/backends/nice.md).

- **gen~ exports build for double-precision Pd** -- `make floatsize=64` compiles genlib as double and names the external `<name>~.<os>-<cpu>-64.so`, the only names pd64 loads. Graph projects still process floats, so their Pd glue now fails to compile for pd64 instead of misreading its buffers. Loading in a pd64 binary is not yet verified. See [docs/dev/double-builds.md](docs/dev/double-builds.md).

- **`gen-dsp platforms` reports build-host support and runtime targets** -- Each platform now declares its kind (`native`, `cross`, `web`), a status per build host (`ci`, `verified`, `untested`, `unsupported`, with notes), artifact extensions per host, and what runs its output (e.g. `Pure Data`, or the Daisy and Circle boards). `gen-dsp platforms --json` emits this under `schema_version` 1, and `gen_dsp.core.support.platform_support()` returns the same dict. Frontends such as dsp-graph read it instead of keeping their own tables. Tests check the README OS table and the `build-examples.yml` matrix against it. A hand-declared table with tests was chosen over CI-generated JSON: it needs no CI run before a status changes.

```bash
gen-dsp platforms --json
```

- **`.gdsp` library with `std` and `user` import roots** -- The 16 examples (moved from `examples/dsl/`) and six components from the DSL guide now ship in the package under `gen_dsp/library/`. `import "std:components/filters/lpf.gdsp":lpf(...)` imports from it, and `user:` from the user library (`GEN_DSP_LIBRARY_DIR` overrides the OS default). `gen-dsp library --json` emits a versioned index of both roots: inputs, outputs, params, description and a ready-made import expression per file. `gen_dsp.library.save_user_component()` validates a name and source before writing atomically, so frontends do not write into the user root themselves.

### Fixed

- **Compiled graphs warned under `-Wall -Wextra`** -- The C and C++ output had unused locals and parameters: `sr` in every `perform`, `self` in the parameter, buffer and peek functions of graphs that have none, input pointers and parameter loads nothing read, and nodes whose value nothing consumes. Hosts that build with `-Werror` had to drop it. Unread inputs and parameters are no longer loaded. The rest are cast to `void`, since unconsumed nodes still run for Peek and state. Compile tests now pass `-Wall -Wextra -Werror` to both compilers.

- **Graph sources ignored `--voices` and `--midi-*`** -- `gen-dsp synth.gdsp -p clap --voices 4` built a monophonic plugin, and `--no-midi`, `--midi-gate/freq/vel` and `--midi-freq-unit` had no effect. The graph path built its `ProjectConfig` without these flags, so MIDI auto-detection always ran with defaults. The `--voices` checks now apply to both sources.

- **Docs gave the wrong project directory** -- The README said `-o` defaults to `./<name>_<platform>`; the default is `build/<name>_<platform>`. Quick starts in the README, `docs/index.md` and the AUv3, Standalone, Csound and Web Audio guides `cd`'d into the old path. Examples that relied on name inference now pass `-n myeffect` so the path is predictable. The Web Audio guide also used `gen-dsp graph compile ... -p webaudio`, which does not exist; a project from a graph is `gen-dsp fm_synth.gdsp -p webaudio`.

- **Pd buffer access was wrong on 64-bit hosts** -- `pd_buffer.h` reads Pd arrays through `t_word`, which is 8 bytes on 64-bit hosts. Its 8-element fallback buffer was declared as `float`, so reads ran past its end. `blend` (used by `splat`) wrote with a `float` stride, so it hit element `offset/2`. A Windows build also compiled genlib as double against single-precision Pd, because `GENLIB_USE_FLOAT32` was set only for macOS and Linux.

- **`.gdsp` imports could read any file** -- `parse` and `parse_multi` opened any path an `import` named. Errors echoed the file's first token and revealed whether a path existed, which leaked data when the source came from a browser (dsp-graph). Given `import_roots`, they now accept only `"<root>:<path>"` imports that resolve inside the root, nested imports included, and errors name the import, not the resolved path. Without roots the old behaviour stays, so existing files keep working.

- **README overstated CI coverage** -- It said every platform was tested in CI. Circle, Csound, Web Audio and the SSP device build are not, and Windows CI covers only CLAP, VST3 and SuperCollider. The OS table now shows the declared status.

- **`doctor` blocked Max on Windows** -- It required macOS, while the Max backend and its docs support Windows. `doctor` now derives host limits from each platform's declared build hosts.

- **Circle builds failed to compile** -- 0.4.0 added `<atomic>` to the Circle wrapper, but Circle compiles with `-nostdinc++`. Every Circle build from a gen~ export failed with `atomic: No such file or directory`. Projects now ship an `atomic` shim, as they already did for `cmath`.

- **Circle SDK built for the wrong Pi** -- The cached `libcircle.a` was always configured for Pi 3 / AArch64. The project Makefile's `RASPPI`/`AARCH` overrides affect only the project's own objects. Pi 0 builds could not link, and Pi 4/5 kernels were built with Pi 3 peripheral addresses. The cache now keeps one Circle tree per `RASPPI`/`AARCH` pair (`circle-src/circle-r<RASPPI>-a<AARCH>`). A `CIRCLE_DIR` tree configured for another target is rejected.

- **Circle SDK setup on Windows** -- Circle's `configure` and `makeall` are bash scripts. They are now run through `bash`, since native Windows cannot run a script by its shebang. Untested on Windows.

- **`doctor` reported Circle ready when it was not** -- It accepted `arm-none-eabi-gcc` alone, but the default board (pi3) needs `aarch64-none-elf-gcc`. It now requires `aarch64-none-elf-gcc` and `bash`, and notes that pi0 boards use `arm-none-eabi-gcc`.

- **`--inputs-as-params` failed on make-based platforms** -- The shell stripped the quotes from `-DREMAP_INPUT_N_NAME="..."` in Makefile recipes, so the name reached the compiler as an identifier. This affected pd, chuck, csound, daisy, circle, vcvrack, webaudio and standalone. Defines are now shell-quoted.

### Changed

- **Python 3.11 is now the minimum** -- Python 3.10 reached end of life on 2026-10-01. Reading `gen-dsp.toml` no longer falls back to `tomli`. Dev-group floors were raised to the locked versions, including ruff 0.17.0. The explicit ruff `select` list keeps the DTZ rules that 0.17.0 removed from its defaults. Python 3.15 is supported and tested in CI alongside 3.11 and 3.14. minihost has no 3.15 wheel, so the dev group skips it there and the runtime plugin checks it drives are skipped on 3.15.

## [0.4.0]

### Added

- **Percussa SSP backend (`-p ssp`)** -- Generates native SSP modules (`.so`) against the Percussa SDK's `PluginInterface`, from gen~ exports and graph files. The four encoders edit pages of four parameters, and a built-in bitmap font draws their names and values on the screen. The module talks to the SDK directly rather than through JUCE, so it builds against a 200-line header and stays out of the JUCE licence. The cost: TheTechnobear's rack-style hosts, which need the JUCE-based `SSPExtendedApi`, cannot load it. The project carries its own clang/lld toolchain file, which downloads the Percussa buildroot once unless `SSP_BUILDROOT` is set. `-DSSP_HOST_BUILD=ON` builds for the host, where `tests/data/ssp_host.cpp` drives the module as Synthor does. Synthor lists a module only if its name is 4 characters and its uid spells the same 4, so both come from one value: `--ssp-name gvb2`, or a default derived from `-n` (`gigaverb` -> `gvrb`) and printed at generation. gen-dsp cannot see the card, so avoiding a collision with an installed module is the user's call. Confirmed on an SSP with gigaverb. See [docs/backends/ssp.md](docs/backends/ssp.md).

- **Percussa SSP JUCE format (`--ssp-format juce`)** -- A second SSP module format, built on the SSP plugin framework (`plugins/common` of [shakfu/ssp](https://github.com/shakfu/ssp)) and TheTechnobear's JUCE fork, as the SSP's own modules are. It gets the framework's editor and compact view and exports `SSPExtendedApi`, so rack-style hosts load it, which the native format cannot. By default the build downloads pinned archives of the framework, JUCE and the SDK (23 MB) into the FetchContent cache; `--ssp-dev-dir` (or `SSP_DEV_DIR`) builds against an existing checkout and its buildroot instead. The cross toolchain now points pkg-config at the sysroot: without it JUCE linked the sysroot's FreeType against the host's newer headers and failed on colour-glyph symbols. See [docs/backends/ssp.md](docs/backends/ssp.md#juce-format).

- **SSP buffers load audio files** -- Each gen~ buffer in an SSP module loads `<buffer>.wav` from a folder named after the module beside `plugins/` (WAV, PCM 16/24-bit or float 32-bit, resized to the file). The JUCE format adds Load with the framework's file browser and keeps the paths in presets. Buffers were globals, so every instance of a module in one Synthor process shared them; each instance now owns its buffers. gen~ code names a buffer as a global, so a generated header renames each name to the running instance's view, reached through genlib's host-reserved `CommonState::api`. A thread-local view was the first design, but on ARM it cost two `__tls_get_addr` calls per sample. Loads are decoded off the audio thread and adopted at the start of a block. See [docs/backends/ssp.md](docs/backends/ssp.md#buffers).

- **TouchOSC control surfaces generated from the manifest** -- A new optional frontend, `gen_dsp.tosc`, turns a plugin's parameter list into a [TouchOSC](https://hexler.net/touchosc) layout via [py2tosc](https://github.com/shakfu/py2tosc) (`pip install gen-dsp[tosc]`). Add `--tosc` to any generate command to write `<name>.tosc` into the project, or run `gen-dsp tosc <source>` against a generated project, a gen~ export, a `manifest.json` or a graph file. Each parameter becomes a captioned fader carrying both an OSC binding addressed `/<plugin>/<param>` and a MIDI CC numbered by parameter index. The OSC argument is scaled into the parameter's declared range and the fader starts at its default, so a room-size parameter over `[0.1, 300]` sends 150 rather than a bare 0.5 -- the reason gen-dsp builds its own layout instead of calling py2tosc's name-only `surface.build()`. Options cover the OSC namespace (`--tosc-prefix`, several segments deep if wanted), page geometry, canvas size, either binding alone, and XML output; `tosc` and `tosc-port` are also accepted in `gen-dsp.toml`. Documented in [docs/tosc.md](docs/tosc.md).

- **OSC receiver glue for the Pd and SuperCollider backends** -- The generated plugins do not speak OSC, so for the two backends that can receive it without new C++ the receiving half is generated too, addressed from the same code as the layout. `<name>_osc.pd` is a playable patch -- `netreceive -u -b <port>` into `oscparse`, routed onto the messages the external already answers to, wired between `adc~` and `dac~`; a parameter whose name contains whitespace, `;`, `,` or `$` cannot be addressed from a Pd message box and is listed in a comment instead of being silently dropped. `<name>_osc.scd` boots the server, wraps the UGen in a SynthDef whose controls carry the parameter defaults, and installs an `OSCdef` per parameter; it has no port of its own, since sclang listens on `NetAddr.langPort`. For the plugin formats no receiver is generated and the surface's MIDI bindings are the way in. Both generators are dependency-free and work without py2tosc installed.

- **`detect` reports parameters initialized outside their declared range** -- A gen~ export can declare a range its own initial value violates, because the generated initializer writes the member directly while only the setter clamps (gigaverb's `revtime` inits to 11 with a declared maximum of 1). gen-dsp has always clamped such a value -- as gen~ itself would on the first parameter write -- but did so silently in two separate layers. `gen-dsp detect <export>` now lists each affected parameter with its initial value, declared range and clamped result, and `--json` carries the same under `out_of_range_params`, so the discrepancy reads as what it is: a bug in the source patch, fixable only in Max. The pre-clamp value is kept on `ParamInfo.raw_default` (`None` when the export is self-consistent) and deliberately left out of `to_dict()`, since it is a parse-time diagnostic rather than IR the backends consume -- the manifest JSON schema is unchanged.

### Changed

- **`.gen-dsp.json` now records the plugin name** -- The project marker carried only the target platform, so a command run against an existing project could not recover the name it was generated under (the user's `-n`, which is usually not the gen~ export's internal `gen_name`). `gen-dsp tosc <project-dir>` uses it to name its output and its OSC namespace consistently with the rest of the project. Markers written by earlier versions lack the key and fall back to the manifest's `gen_name`.

- **The CLAP validator used by the test suite is pinned** -- `tests/conftest.py` cloned clap-validator from `main`, so its checks and its output format could change under CI and break a build with no change on this side -- which is exactly what happened. The fixture now fetches a pinned commit by SHA and records it next to the binary, rebuilding only when the pin is bumped.

- **Ruff rule set pinned in `pyproject.toml`** -- `[tool.ruff.lint] select` lists the 413 rules that ruff 0.16.10 enables by default. With no `select`, the upgrade to 0.16 enabled them silently and `make lint` failed on 170 existing violations, now fixed. Exact codes over linter prefixes: 30 of the 38 linters are only partly enabled, and a prefix also admits rules added in later releases.

- **`eval_genexpr` raises `TypeError` for a non-Data buffer argument** -- A buffer operator whose first argument is not a Data name previously raised `ValueError`.

### Fixed

- **`--inputs-as-params`: instances shared their remapped values** -- The values and the buffers filled with them were `static` in `gen_remap_inputs.h`, so all instances of a plugin in one host process shared them: setting a remapped parameter on one instance set it on all, and instances running on different threads raced on the buffers. Each instance now keeps both in genlib's host-reserved `CommonState::parammap`, attached in `wrapper_create` in all 14 backends that remap. Buffers are sized to the block given at creation (512 to 8192 samples); a longer block runs in pieces, where samples past 8192 previously read stale values. `tests/test_remap_instances.py` builds every backend's bridge with two instances under ASan and TSan.

- **SSP modules exported more than their entry points** -- genlib's replacement `operator new`/`delete` and inline `std::` template instances were exported: default visibility in `<new>` and libstdc++ overrides the hidden preset. Modules loaded into one Synthor process could bind each other's. A linker version script (`ssp_exports.map`) now exports only the entry points; tests check the exported set.

- **CLAP: loading state no longer leaves the host showing stale parameter values** -- `clap_plugin_state::load()` wrote the restored values into the gen state without telling the host, so a host that caches parameter values (all of them do) kept displaying and automating the pre-load ones until something else forced a refresh. It now calls `clap_host_params::rescan(CLAP_PARAM_RESCAN_VALUES)`, which is safe to do inline because `load()` runs on the main thread. This is what clap-validator's `state-reproducibility-basic`/`-binary`/`-buffered` checks were failing on.

- **CLAP: the reported parameter default is now a constant** -- `params_get_info()` returned the parameter's *current* value as `default_value`, clamped into the declared range. A default that moves is a contract violation: CLAP hosts treat a changed default as requiring a full parameter rescan, so every state load looked like a plugin redefinition. It also disagreed with `params_get_value()` whenever a gen~ initial value sat outside its declared range, since only the reported default was clamped and never the live value. Both are fixed by clamping the live value once at creation and snapshotting the result, so the default is fixed for the lifetime of the instance and always agrees with what the host reads back.

- **CLAP: parameter values survive activation** -- `activate()` destroys and rebuilds the gen state for the new sample rate and block size, which resets every parameter to its gen~ initial value. Anything the host had set -- automation, or state loaded before activation, which is the normal order for a session reload -- was silently discarded. The current values are now carried across the rebuild, matching what the AudioUnit backend already did.

- **AudioUnit: parameter values are clamped to their declared range at creation** -- Same underlying gen~ quirk as the CLAP default fix above: the plugin reported a clamped default through `kAudioUnitProperty_ParameterInfo` while actually running at the raw initial value, and the two converged only when something first wrote the parameter -- an audible jump on a patch like gigaverb. The live values are now pulled into range in the factory, before any host query, and `AUGenInitialize()` carries them across re-initialization as before. The VST3 and LV2 backends were already immune: VST3 writes every parameter from the (clamped) controller default in `setActive()`, and LV2 writes its control ports into the gen state on every `run()`.

- **Graph: SVF filters no longer produce non-finite output below ~4 kHz** -- The TPT prewarp `tan(pi * f / sr)` diverges as the cutoff approaches Nyquist, so a graph whose cutoff exceeds `sr/2` -- easy to reach at a low sample rate, and hosts probe down to 1 kHz -- emitted `inf` from the first block. The `subtractive_synth` example (2 kHz cutoff) did exactly this at 1234.57 Hz. The prewarp frequency is now clamped to `0.49 * sr` in both the C++ emitter and the Python simulator, so the two stay in agreement.

- **The CLAP validation helper could never pass** -- `validate_clap()` asserted `"0 failed" in result.stdout`, but clap-validator colours its summary line unconditionally (honouring neither `NO_COLOR` nor a non-tty stdout), so the literal text was never present and every CLAP build-integration test failed wherever cargo was available. The helper now strips ANSI escapes before parsing the counts, and fails loudly if the summary line cannot be found at all rather than passing by accident. It also tolerates -- and only -- failures the validator self-diagnoses as its own bug, which the pinned revision hits on any plugin exposing zero parameters (it divides by the parameter count in `param-conversions`).

## [0.3.3]

### Fixed

- **Parameter identifier collisions no longer produce duplicate symbols** -- The three identifier sanitizers (`Platform.sanitize_c_identifier`, `SuperColliderPlatform._sanitize_sc_arg`, `_sanitize_input_name`) coerce one name at a time and so could not see that two distinct parameter names had reduced to the same identifier: `"a b"`, `"a-b"`, `"a/b"` and `"a.b"` all became `a_b`, and (for input remapping) `""` and `"!!!"` both became `input_`. The result was duplicate `lv2:symbol` values in a plugin's TTL (an LV2 spec violation, since symbols must be unique across all ports), duplicate SuperCollider `*ar` argument names, and duplicate manifest parameter names. A new group-level pass, `gen_dsp.core.naming.uniquify_identifiers` (also exposed as `Platform.uniquify_identifiers` for platform authors), now disambiguates each generator's identifiers as a set: the first occurrence is left untouched -- so the common no-collision case is byte-identical to before -- and later ones become `a_b_2`, `a_b_3`, ... , skipping any suffix already in use. This matches the renaming convention the gen~ transpiler adopted in 0.3.2.

- **Parameters can no longer shadow audio, MIDI, or input port names** -- The LV2 control-port symbols are now disambiguated against the `in<i>`/`out<i>`/`midi_in` port symbols emitted alongside them, and the SuperCollider parameter arguments against the `in<i>` audio-input arguments they share a single `*ar` argument list with. A parameter named `in0` previously emitted a second port with that symbol (LV2) or a repeated argument name (SC). Remapped-input parameters are likewise disambiguated against the parameters already present in the manifest.

- **SuperCollider reserved words are escaped in generated argument names** -- A parameter named after an sclang keyword (`var`, `arg`, `this`, `nil`, `true`, `false`, ...) or pseudo-variable (`thisProcess`, ...) previously passed through `_sanitize_sc_arg` unchanged and emitted a `.sc` class file that sclang rejects as a syntax error. Such names now take a trailing underscore (`var` -> `var_`), consistent with the collision-renaming convention above. The keyword set is `gen_dsp.platforms.supercollider.SC_RESERVED`.

  C and C++ keywords are deliberately *not* escaped by `Platform.sanitize_c_identifier`. Its only caller is the LV2 backend, which uses the result as an `lv2:symbol`; the LV2 spec constrains a symbol to the character-class pattern `[_a-zA-Z][_a-zA-Z0-9]*` (`lv2core.ttl`), which `float` satisfies, and the accompanying prose notes only that this class "is, among other things, a valid C identifier" rather than reserving keywords. Since a symbol is a strong identifier that hosts persist for automation and preset state, rewriting it would break saved sessions to fix nothing. A backend that emits a parameter name into actual C or C++ source must escape keywords at that site; the docstring records this.

## [0.3.2]

### Added

- **New graph node types and operators (gen~ coverage, Tier 1)** -- Four additions widen the graph frontend's gen~ coverage, each wired through every layer (model, C++ emitter, simulator, constant-fold/CSE, gen~ transpiler, differential evaluator, `.gdsp` DSL, serializer, visualizer) with a dedicated test module and differential-corpus cases. (1) Bitwise operators `bitand`/`bitor`/`bitxor`/`bitshift` (on `BinOp`) and `bitnot` (on `UnaryOp`), operating on the 32-bit-integer value of their float operands; the scalar semantics live once in `gen_dsp.graph.bitops` so the three Python evaluators (simulate, fold, transpile-eval) cannot drift, and the emitted GenExpr uses gen~'s named bitwise operators. (2) An `interp` node with `linear` and `cosine` modes -- the two-point interpolation `Mix` (linear-only) could not express. (3) A `nearest` interpolation mode on `BufRead`/`DelayRead` (round-half-up index versus `none`'s truncation). (4) A `train` impulse-generator node emitting a one-sample `1.0` each cycle at a given frequency, a trigger source distinct from the bipolar `PulseOsc`. gen~'s `rate` and four-point cubic/spline `interp` are intentionally deferred (ambiguous or Max-unverifiable semantics; `RateDiv` and the existing `buf_read`/`delay_read` cubic paths already cover the practical cases). The gen~ `bitshift` direction is a defined-but-Max-unverified convention (non-negative shifts left, negative right, amount masked to `[0, 31]`), consistent across all emitters so the differential harness stays meaningful. Five demo patches in `examples/dsl/` exercise the new operators -- `bitcrush` (bit-depth reduction), `bitglitch` (XOR/OR oscillator cross-modulation), `sh_sequencer` (`train`-clocked sample-and-hold), `wavemorph` (cosine `interp`), and `lofi_wavetable` (`nearest` buffer reads) -- each built end-to-end by the existing example-build test suite. See `docs/graph/coverage.md` for the full coverage analysis and the rejected-Tier-2 (multichannel / host-bound buffer) spike finding.

- **Reserved-word substitutions are now obtainable as a dictionary** -- `genexpr_rename_map(graph)` in `gen_dsp.graph.transpile` (and `gen-dsp genexpr --rename-map <graph>`, which emits the same mapping as JSON) returns the exact `{original -> safe}` identifier substitutions the transpiler applies for gen~ keyword/operator collisions, without parsing the codebox header comments. The graph is subgraph-expanded first, so the map matches what `transpile_to_genexpr()` emits, and insertion order follows the source (params first, then nodes, both in declaration order). Intended for external editors and tools that need to correlate `.gdsp` source identifiers with the names appearing in generated GenExpr source.

### Changed

- **gen~ transpiler auto-renames reserved-word collisions** -- A graph param name or node id that collides with a gen~ reserved word or operator (e.g. a param named `mix`, or a node named `scale`/`step`/`noise`, and the `in<N>`/`out<N>` I/O-slot names) is now automatically rewritten to a safe, unique identifier instead of raising a `ValueError`. The rename appends a single trailing underscore (`mix` -> `mix_`), falling back to a numbered suffix (`mix_2`, `mix_3`, ...) only when the underscored name is already taken, and is applied consistently everywhere the name appears -- the `Param` declaration, every reference, ref-bearing fields (`buffer`/`delay`/`gate`), output sources, and `control_nodes`. Each rename is recorded as a comment in the emitted codebox header. A `.gdsp` source therefore no longer has to be hand-edited to dodge gen~ keywords before transpiling. Invalid C identifiers and C/C++ reserved words that are not also gen~ words (e.g. `double`) still raise, since those indicate a genuinely broken graph rather than a mechanically fixable collision.

## [0.3.1]

### Added

- **Experimental `.gdsp` -> gen~ codebox (GenExpr) transpiler** -- New `gen-dsp genexpr [-o FILE] <graph.gdsp|graph.json>` command (and `transpile_to_genexpr()` in `gen_dsp.graph.transpile`) re-emits a DSP graph as gen~ `codebox` source for pasting into Max/MSP, and as a differential-validation oracle for gen-dsp's own C++ compiler. Output goes to stdout by default or to a `.genexpr` file with `-o`. Emission follows a hybrid, native-preferred policy: a node maps to a native gen~ operator where its semantics provably match gen-dsp's C++ (`clamp`, `wrap`, `scale`, `mix`, `delta`, the comparison ops, ...), and otherwise to faithful arithmetic mirroring `compile/nodes.py` -- single-sample state via `History`, ring buffers and tables via `Data` + `peek`/`poke`/`dim`. Coverage spans oscillators, all five filters, delay lines (none/linear/cubic interpolation, feedback topology), the buffer/table family, the state/timing and routing nodes, and `ADSR`. `Noise` emits gen~'s native `noise()` (tagged in `NON_DETERMINISTIC_OPS`: a valid codebox for Max, but not differentially comparable). `Buffer(fill="sine")` (a codebox cannot statically initialize a wavetable) and the `fast*` approximation ops (`fastexp` is an IEEE bit-trick with no GenExpr equivalent) raise `GenExprUnsupportedError` rather than emit wrong code. The feature is experimental and intentionally not part of the public `gen_dsp.graph` API surface beyond the CLI command.

- **Automated differential harness for the transpiler** -- `gen_dsp.graph.transpile_eval` is a Python gen~-semantics evaluator (tokenizer + Pratt parser + per-sample interpreter) for emitted codeboxes, modelling unit-delay `History`, immediate bounds-checked `Data`/`peek`/`poke`/`dim`, and gen~'s protected division. `tests/graph/test_transpile_differential.py` diffs `eval(transpile(graph))` against the `simulate.py` reference across a ~50-case corpus and finds them bit-exact, so a transcription bug in any node emission fails CI. This validates the transpiler's emission against an independent Python reference; validating gen-dsp's operator semantics against Cycling '74's actual gen~ still requires Max in the loop (`Noise` and other `NON_DETERMINISTIC_OPS` are excluded from the corpus).

## [0.3.0]

### Added

- **Web Audio runtime buffer loading** -- The `webaudio` backend can now fill gen~ buffers with sample data at runtime. New Emscripten exports (`wa_load_buffer`, `wa_get_num_buffers`, `wa_get_buffer_name`) are backed by a genlib-side `wrapper_load_buffer()` that copies interleaved float samples into the `WebaudioBuffer` instances. The AudioWorklet (`processor.js`) handles a `load-buffer` message (queued until the WASM module is ready, then applied between render quanta), and the generated `index.html` adds a file input per buffer that decodes an audio file via `decodeAudioData()` and posts the samples to the worklet. Previously buffers were allocated but unfillable, so buffer-backed patches (sample players, wavetables) ran silent; effects and parameter-driven generators were unaffected. Covered by a Node.js round-trip integration test (`test_buffer_loading_rampleplayer`).

- **GDSP DSL `split()` / `merge()` composition** -- The fan-out/fan-in combinators are now callable from `.gdsp` source (previously available only via the Python `gen_dsp.graph.algebra` API). They accept two graph operands (graph references, partially-applied graph calls, or nested compositions), compose with `>>` and `//`, and lower to a `Subgraph` wrapping the composed graph. `split(a, b)` distributes `a`'s outputs cyclically across `b`'s inputs (requires `len(b.inputs) % len(a.outputs) == 0`); `merge(a, b)` sums groups of `a`'s outputs into `b`'s inputs (requires `len(a.outputs) % len(b.inputs) == 0`).

- **GDSP DSL external file imports** -- `name = import "file.gdsp":graph(input=..., param=...)` references a graph defined in another `.gdsp` file and instantiates it as a `Subgraph`, with the same keyword-only argument rules as an in-source subgraph call. The graph name may be omitted when the target file defines exactly one graph. Relative paths resolve against the importing file's directory (the current working directory for string sources); each file is parsed and compiled at most once per top-level compilation (shared module cache, so diamond imports reuse the result); and import cycles -- direct (`a -> a`) or transitive (`a -> b -> a`) -- raise a `GDSPCompileError` reporting the chain instead of recursing without bound. This supersedes the deliberate "external imports are not supported" error added in 0.2.0.

- **`list -v` / `list --json`** -- The `list` command can now show per-platform metadata: each platform carries a `description` and `build_system`, and `gen-dsp list -v` prints an aligned table (name, build system, file extension, description) while `gen-dsp list --json` emits the same as JSON. Plain `gen-dsp list` still prints bare platform names (unchanged), so existing scripts are unaffected.

- **`list --boards <platform>`** -- Dynamically lists the valid `--board` variants for a platform (Daisy, Circle), with `--json` support, via a new `Platform.list_boards()` method. The `--board` help text now points at this command instead of hardcoding the board set, so the advertised boards cannot drift from the validated set.

- **`build` platform auto-detection** -- Project generation now writes a `.gen-dsp.json` marker to the project root recording the target `platform` (and `board`/`version`). `gen-dsp build` reads it when `-p/--platform` is omitted, so rebuilding an existing project no longer requires repeating the platform (it falls back to `pd` only if no marker is present). The platform is recorded in a separate marker rather than in `manifest.json`, keeping the manifest IR front-end- and platform-agnostic.

### Changed

- **`graph` visualization subcommand renamed `dot` -> `viz`** -- The graph visualization subcommand is now `viz` (the previous name was tied to the Graphviz DOT format; `viz` leaves room for other output formats later). The former `dot` name is retained as a hidden, deprecated alias that still works but prints a deprecation warning to stderr. The Python API (`graph_to_dot()`/`graph_to_dot_file()`) is unchanged.

- **`Builder` owns project platform detection** -- The platform auto-detection logic (reading a project's `.gen-dsp.json` marker) moved from a standalone CLI helper into `Builder.detect_platform()`, and `Builder.build()`/`clean()` now accept `target_platform=None` to auto-detect (falling back to `pd`). This gives the `Builder` class cohesive responsibility for "build this project directory" and de-duplicates the CLI. The existing `Builder(project_dir).build(platform)` call with an explicit platform is unchanged.

- **Strict template substitution** -- All platform generators now render templates through a shared `substitute_strict()` (`platforms/base.py`) instead of `string.Template.safe_substitute()`. An undefined `$placeholder` or a malformed bare `$` now raises a `ProjectError` naming the template and the offending token at generation time, rather than silently emitting a literal `$token` into a broken build file. Literal `$` in templates must be written `$$` (as make/CMake variables already were). Added unit tests for the helper (`tests/test_template_substitution.py`) and a `manifest` CLI integration test (`tests/test_cli.py::TestManifestCommand`).

- **Packaging metadata** -- Added the newer platform names (chuck, audiounit, clap, vst3, lv2, supercollider, vcvrack, daisy, circle) to `pyproject.toml` `keywords`, and the `Operating System :: Microsoft :: Windows` classifier (Windows was already supported but unadvertised).

- **Parser/manifest test fixtures for more DSP shapes** -- Added minimal hand-authored gen~-style fixtures (`mono_gain`, `multitap`, `octoverb`) and `tests/test_fixture_shapes.py` to cover shapes the real exports did not: mono (1-in/1-out), high channel count (8-in/8-out), multiple buffers, and zero-parameter effects. These are parse/IR-only fixtures (no genlib sources, not buildable) reproducing only the idioms the parser and manifest read.

- **Core API guide for library users** -- Added a hand-written, example-driven guide (`docs/api/core-guide.md`) walking through the `gen_dsp.core` pipeline (parse -> manifest -> generate -> build), wired into the docs nav and linked from the API index. Filled the missing docstrings on the public `Manifest`/`ParamInfo`/`RemappedInput` serialization methods so the auto-generated reference pages are complete.

- **Architecture diagrams** -- Added `docs/architecture.md` with Mermaid diagrams covering the pipeline data flow (gen~ and graph front ends into the shared `Manifest`), CLI orchestration, the platform registry grouped by build system, and the header-isolation pattern. Enabled Mermaid rendering in the mkdocs config and linked the page from the docs index and `CLAUDE.md`.

### Fixed

- **Explicit UTF-8 when reading graph / DSL files** -- `.gdsp` source and graph JSON files are now read with `encoding="utf-8"` instead of the platform default locale encoding, avoiding decode errors on systems whose default is not UTF-8 (e.g. some Windows configurations); this matches the rest of the codebase. Also chained the re-raised `ValueError`/`ValidationError` in input remapping and graph parsing to their originating exception (`raise ... from exc`) for clearer tracebacks.

- **SuperCollider argument names starting with a digit or underscore** -- `_sanitize_sc_arg()` guaranteed a lowercase-letter start only for uppercase- and digit-leading names; a symbol-only or underscore-leading parameter name (e.g. `"!!!"` -> `"___"`, `"_x_"`) produced an SC `arg` beginning with `_`, which is invalid SuperCollider syntax. The guard now prefixes any name that would not otherwise start with a lowercase letter. Added edge-case tests for all three identifier sanitizers in `tests/test_sanitize.py`.

- **Unescaped `$` tokens in CMake templates** -- Three template tokens survived only by `safe_substitute`'s leniency and would have broken under strict substitution: `$ENV{...}` in the AudioUnit and CLAP `CMakeLists.txt` templates, and `$<SEMICOLON>` (a generator expression) in the VST3 template. All are now `$$`-escaped to match their sibling templates; generated output is unchanged.

- **Subgraph expansion of passthrough outputs** -- `expand_subgraphs()` mis-expanded any subgraph whose output is sourced directly from one of its inputs or params (a passthrough), emitting a bogus prefixed reference (e.g. `p__input`) that then failed graph validation. The output source is now resolved through the same rewrite map used for node bodies, so passthrough outputs map to the parent ref (or constant value) and inner-node outputs keep their prefixed IDs. This also fixes inline `>>` / `//` / `split` / `merge` compositions, whose composed graphs routinely contain passthrough outputs -- their post-expansion validity was previously untested.

## [0.2.0]

### Added

- **Project config file (`gen-dsp.toml`)** -- The default command now reads defaults from a `gen-dsp.toml` (auto-loaded from the current directory, or via `--config PATH`); a bare `gen-dsp` runs from it. Keys mirror the CLI options (hyphens or underscores), `platform` may be a list or `all`, and any CLI flag overrides the file. This makes repeated/CI builds reproducible without long flag strings. TOML is read with the standard-library `tomllib` on Python 3.11+, falling back to `tomli` on 3.10 (with a clear error if absent), keeping the core dependency-free on modern Pythons. Unknown keys and bad value types are reported with clear errors. See `examples/gen-dsp.toml`. (REVIEW.md section 6.3)

- **Multi-target generation** -- The default command's `-p/--platform` now accepts a comma-separated list (`-p clap,vst3,au`) or `all`, generating (and building, unless `--no-build`) each target from a single parse of the source. With multiple targets, `-o` is treated as a parent directory (each target lands in `<o>/<name>_<platform>`); single-target behavior is unchanged. A per-target summary is printed and the command exits non-zero if any target fails, while continuing past failures (e.g. a graph target a platform does not support). (REVIEW.md section 6.2)

- **`gen-dsp doctor` command** -- New diagnostic that reports, per platform, whether the host has the tools needed to build (CMake/Make, C/C++ compilers, ARM/AArch64 cross-toolchains, Emscripten, Xcode, git), with install hints for anything missing. Auto-fetched SDKs (CLAP/VST3/LV2/SC headers, Rack SDK, libDaisy, Circle, miniaudio) are reported as informational notes rather than hard prerequisites. Supports `-p <platform>` to check one platform and `--json` for machine-readable output; exits non-zero when a requested platform is not ready, so it works as a CI gate. Requirements live in `gen_dsp/core/doctor.py`. (REVIEW.md section 6.1)

- **REVIEW.md** -- Package review covering architecture, code quality, features, and user value, with prioritized refactoring and feature-enhancement opportunities (e.g. routing the graph path through the platform registry, table-driving the `graph/compile.py` state emitters, lifting shared platform machinery into the base class, and product ideas like a `gen-dsp doctor` prerequisites check and multi-target generation).

### Changed

- **Single version source of truth** -- Consolidated the three divergent version strings -- the package `__version__`, `gen_dsp.graph.__version__` (was `0.1.6`), and `Platform.GENEXT_VERSION` (was `0.8.0`, also the `Manifest` default) -- into one dependency-free `gen_dsp/version.py` (`__version__`), imported everywhere (a leaf module, so it is safe to import during package initialization). Generated projects are now stamped with the package version (`0.2.0`) instead of `0.8.0`. The generated build-file/C define and its template plumbing were renamed `GEN_EXT_VERSION`/`genext_version` -> `GENDSP_VERSION`/`gendsp_version`.

- **Normalized internal "dsp-graph" naming to "graph"** -- The in-tree graph backend referred to itself as "dsp-graph" -- the name of the separate companion web app ([shakfu/dsp-graph](https://github.com/shakfu/dsp-graph)) -- which was confusing. Internal identifiers, the manifest `source` value (`"dsp-graph"` -> `"graph"`), CLI source labels, the `_require_dsp_graph()` -> `_require_graph()` guard, and generated-file comments now use "graph"/`gen_dsp.graph`. The `pip install gen-dsp[graph]` install hint and the external-repo links are unchanged.

- **Clearer GDSP DSL diagnostics for builtin calls** -- Builtin calls (`clamp`, `select`, `scale`, oscillators, etc.) now report argument errors as `GDSPCompileError` with `line:col` instead of silently dropping extra arguments or surfacing a raw pydantic error. Too many positional args, unknown keyword args, and missing required args each give a precise message (e.g. `'clamp' takes at most 3 argument(s) (a, lo, hi), got 4`). (REVIEW.md section 6.7)

- **`gen-dsp detect` now introspects graph files too** -- `detect` auto-detects its argument: a directory is analyzed as a gen~ export (as before), while a `.gdsp`/`.json` file is analyzed as a graph, reporting name, I/O, parameters (with ranges), a node-type breakdown, buffers, delay lines, and validity (text or `--json`). The graph-loading logic is now a shared `_load_graph_file()` helper used by both `detect` and the default command. (REVIEW.md section 6.6)

- **`gen-dsp cache` shows sizes and can prune** -- The `cache` command now reports the on-disk size of each cached SDK and the cache total, and `gen-dsp cache --prune` deletes them to reclaim space (with a confirmation prompt, `-y/--yes` to skip it, and `--dry-run` to preview). Added `dir_size()`/`format_size()` helpers in `gen_dsp.core.cache`. (REVIEW.md section 6.4)

- **Generation-safety hardening** -- (1) Plugin names (`ProjectConfig.validate`) and graph identifiers (node IDs, params, I/O names in `compile_graph`) are now rejected if they are C/C++ reserved words via a shared `gen_dsp.core.identifiers` module -- previously a name like `int` or `float` passed the identifier regex and then failed to compile. (2) The graph subpackage's import guard (`gen_dsp/graph/__init__.py`) now only treats a *missing pydantic* as "feature unavailable"; an import error originating inside the graph modules themselves propagates instead of being silently swallowed. (3) The DSL's reserved-but-unimplemented `import` statement now raises a clear, deliberate-limitation error pointing to the Python composition API rather than a "not yet supported" TODO. (REVIEW.md section 5.6)

- **De-duplicated the CLI default-command handlers** -- The identical build-or-print-next-steps tail of the gen~-export and graph default commands is now a single `_build_or_next_steps()` helper in `cli.py`. (REVIEW.md section 5.5)

- **Split the three large modules into packages** -- `graph/compile.py` (1776 LOC) -> `graph/compile/` (`common`, `state`, `nodes`, `__init__`); `graph/dsl.py` (1881 LOC) -> `graph/dsl/` (`lexer`, `parser`, `lower`, `__init__`); `platforms/circle.py` (1827 LOC) -> `platforms/circle/` (`boards`, `sdk`, `chain`, `dag`, `__init__`). Each package's `__init__` preserves the existing public import paths (e.g. `from gen_dsp.graph.compile import compile_graph`, `from gen_dsp.platforms.circle import CirclePlatform`) so no call sites changed. Pure reorganization with no behavior change: generated C++ and project files are byte-for-byte identical across all example graphs and platforms. (REVIEW.md section 5.4)

- **Shared platform machinery lifted into the `Platform` base class** -- Replaced per-module reimplementations with shared helpers: `render_template()` (supersedes the four differently-named template renderers `_generate_from_template`/`_render_template` and backs every `_generate_cmakelists`/`_generate_makefile`, so CMake/Make platforms now only assemble the variable dict); `find_output_by_pattern()` (a consistent glob-with-missing-output policy adopted by 14 of 15 platforms); and `capitalize_first()` + `sanitize_c_identifier()` (deduplicating the copies in ChucK/SuperCollider/LV2). Generated output is byte-for-byte identical across the export and graph paths for all platforms. (REVIEW.md section 5.3)

- **Table-driven state emitters in `graph/compile.py`** -- The five parallel `isinstance` chains that emitted per-node state (`_emit_state_fields`/`init`/`reset`/`load`/`save`, ~40 cases each) are replaced by a single `_STATE_EMITTERS` registry mapping each node type to one `_StateEmitter` that describes all five passes in one place. Adding a stateful node is now a single registry entry instead of five coordinated edits across 300+ lines. An import-time assertion cross-checks the registry against `_STATEFUL_TYPES` (accounting for by-reference types like `DelayRead`/`BufRead`/`Cycle` that hold no state of their own), so a new stateful node type missing its state handling fails loudly at import rather than silently miscompiling. Generated C++ is byte-for-byte identical across all example graphs. (REVIEW.md section 5.2)

- **Graph path routed through the platform registry** -- The graph frontend's project generation no longer lives in `core/project.py` as a ~500-line method with an `if platform == "..."` ladder and inline Daisy/Circle C++ heredocs. `Platform` now defines `generate_from_graph()` (shared orchestration: compile graph, emit adapter, copy templates, write build file) plus a `_write_graph_platform_files()` hook that each platform overrides for its extras (AudioUnit `Info.plist`, LV2 TTL metadata, VCV Rack `plugin.json`/panel SVG, Daisy/Circle board wrappers, Web Audio bridge). `core/project.py._generate_from_graph` is now a thin delegator with no per-platform branching, no graph imports, and no calls into private platform methods. This restores the one-location-per-platform invariant (adding a platform is again a single-module change) and removes `core`'s dependency on `graph/` and on platform internals. Generated output is byte-for-byte identical across all 14 graph-capable platforms. (REVIEW.md section 5.1)

### Fixed

- **VST3: broaden cross-compile guard for env-script SDKs** -- The `moduleinfotool` guard in the VST3 template now also disables when the `CROSS_COMPILE` environment variable is set, not only when `CMAKE_CROSSCOMPILING` is true. Env-script cross toolchains (e.g. Elk's `source environment-setup; cmake -B build`) export `CROSS_COMPILE` but can leave `CMAKE_CROSSCOMPILING` unset, so the guard previously did not fire for them and the ARM-built `moduleinfotool` failed to run on the x86 host. Also added regression tests for the codebox buffer over-counting case (`Data` buffers passed as function arguments). ([#5](https://github.com/shakfu/gen-dsp/issues/5), [#6](https://github.com/shakfu/gen-dsp/issues/6))

- **AUv3: buffer struct casing** -- `auv3_buffer.h` defined `Auv3Buffer` while `_ext_auv3.cpp` instantiated `AUv3Buffer`, so any AUv3 plugin *with buffers* failed to compile (thanks @caitp, [#8](https://github.com/shakfu/gen-dsp/pull/8)). Added regression tests in `tests/test_auv3.py`: a non-gated generation check that the buffer struct name in the header matches what the adapter instantiates (runs on every platform), plus an AUv3-with-buffers build-integration test (macOS + Xcode). The existing gigaverb build test could not catch this -- with no buffers the adapter's buffer branch never compiles.

- **Test suite: offline-safe SDK build gating** -- Build-integration tests that download a platform SDK on first run (VCV Rack via urllib, Daisy/Circle via git clone, and the CMake FetchContent platforms clap/vst3/lv2/sc) hard-failed when run offline instead of skipping. Added a cache-aware network gate -- `skip_if_sdk_download_needed()` in `tests/helpers.py` plus an autouse `_gate_sdk_network` fixture in `tests/conftest.py` that fires only for tests requesting `fetchcontent_cache`. A build test now skips only when its SDK is uncached *and* the required host is unreachable, so cached offline runs still build and unit tests are unaffected.

- **Test suite: CMake FetchContent populate flakiness** -- `fetchcontent_cmake_args()` in `tests/helpers.py` (used at every CMake build-test call site, including the graph `test_integration` clap build) now passes `-DFETCHCONTENT_SOURCE_DIR_<NAME>` for each cached SDK so CMake consumes the existing checkout directly instead of re-running its download/populate step, which intermittently failed copying an internal stamp file ("Failed to copy script-last-run stamp file") when `-subbuild` state was wiped between sessions while `-src` was kept. On a fresh cache no overrides are added and normal population runs.

- **Test suite: VST3 SDK utility-build flakiness** -- CMake build tests now pass `-DSMTG_ENABLE_MODULE_INFO=OFF`. With it on (the native default), the VST3 SDK builds its `moduleinfotool` utility, which drags the SDK's `vst-hosting` sources (validator, tests) into the shared SDK build tree despite hosting examples being disabled; those built non-deterministically ("No rule to make target libsdk_hosting.a", missing `.o.d` files). The plugin loads without `moduleinfo.json`, so coverage is unaffected, and VST3 test builds are now stable and ~30% faster. Harmless for non-VST3 projects, which never read the variable.

## [0.1.19]

### Added

- **mkdocs documentation site** -- Added [mkdocs-material](https://squidfunk.github.io/mkdocs-material/) documentation with [mkdocstrings](https://mkdocstrings.github.io/) for auto-generated API reference from Python docstrings. Covers all 15 platform backends, core modules (parser, manifest, project, builder, patcher, cache, MIDI), platform base classes, error hierarchy, and the full graph frontend (models, compile, validate, optimize, simulate, algebra, adapter). New Makefile targets: `docs-build`, `docs-serve`, `docs-deploy`. Published at <https://shakfu.github.io/gen-dsp/>.

- **`--cache-dir` CLI option** -- Explicit FetchContent cache directory override that gets baked into the generated `CMakeLists.txt`. Useful for Docker builds or other environments where you want a specific, fixed cache path. Priority order: `GEN_DSP_CACHE_DIR` env var (at CMake configure time) > `--cache-dir` (baked in) > OS-appropriate default (resolved at configure time).

### Changed

- **Maximum buffer count increased from 5 to 8** -- All platform templates, buffer header templates, and project validation now support up to 8 named buffers per plugin. Affects PureData, Max/MSP, ChucK, AudioUnit, CLAP, VST3, LV2, SuperCollider, VCV Rack, Daisy, Csound, Standalone, and WebAudio backends.

### Fixed

- **CMake: portable FetchContent cache resolution** -- The generated `CMakeLists.txt` no longer bakes an absolute host-specific cache path (e.g. `/Users/username/Library/Caches/gen-dsp/fetchcontent/`) at project-generation time. Instead, the OS-appropriate cache directory is resolved at CMake configure time, so projects generated on macOS build correctly on Linux (e.g. in Docker containers) without manual `CMakeLists.txt` edits. ([#5](https://github.com/shakfu/gen-dsp/issues/5))

- **VST3: cross-compilation `moduleinfotool` guard** -- Added `if(CMAKE_CROSSCOMPILING)` guard to disable `SMTG_ENABLE_MODULE_INFO` when cross-compiling. The VST3 SDK's `moduleinfotool` is compiled as a host-architecture binary but fails to run under cross-compilation (e.g. ARM target on x86 Docker host). Native builds are unaffected. ([#5](https://github.com/shakfu/gen-dsp/issues/5))

- **Parser: buffer detection priority** -- `Data` member declarations (codebox `Data` pattern with `.reset("name", ...)`) are now checked first and treated as authoritative when present. The direct buffer access pattern (e.g. `sample.dim`, `sample.read()`) is used only as a fallback. This prevents over-counting when codebox function arguments alias the same underlying buffer.

## [0.1.18]

### Added

- **Standalone backend** -- New `standalone` platform (the 13th backend) that generates self-contained CLI audio applications using [miniaudio](https://miniaud.io/) (public domain, single-header, zero-dependency). Processes real-time audio from system default input/output devices. CLI flags: `-sr` (sample rate), `-bs` (block size), `-p <name> <value>` (set parameter), `-l` (list parameters). Works with both gen~ exports and dsp-graph compiled graphs. Cross-platform: macOS (CoreAudio), Linux (ALSA/PulseAudio), Windows (WASAPI). Mono gen~ outputs are automatically duplicated to stereo for device compatibility. miniaudio.h is downloaded at build time (no bundled dependency). Platform key: `"standalone"`.

- **AUv3 backend** -- New `auv3` platform (the 15th backend) that generates macOS Audio Unit v3 plugins as App Extensions (`.appex`) inside a host application (`.app`). Uses `cmake -G Xcode` to produce the nested bundle structure required by PluginKit for system-wide AU discovery. Implements `AUAudioUnit` subclass in Objective-C++ with `AUParameterTree` for parameters and `internalRenderBlock` for realtime-safe audio processing. Handles float (gen~) to float (AUv3 non-interleaved) zero-copy I/O. Auto-detects `aufx` (effect) vs `augn` (generator) vs `aumu` (MIDI instrument) from I/O configuration. Requires macOS + Xcode + CMake >= 3.19. Works with both gen~ exports and dsp-graph compiled graphs. Platform key: `"auv3"`.

- **Csound backend** -- New `csound` platform (the 14th backend) that generates Csound opcode plugins via the `csdl.h` C API. Audio inputs map to a-rate args, parameters to k-rate args, audio outputs to a-rate outputs. OENTRY type strings are auto-generated from the gen~ manifest I/O counts. Handles float (gen~) to MYFLT/double (Csound) conversion. Supports sample-accurate timing (`ksmps_offset`/`ksmps_no_end`). Header discovery: macOS CsoundLib64.framework, Homebrew, or `/usr/local/include/csound`. No link against libcsound (header-only plugin API). Works with both gen~ exports and dsp-graph compiled graphs. Platform key: `"csound"`.

### Fixed

- **VST3: guard against duplicate `initialize()` calls** -- Added `mInitialized` flag to `GenVst3Plugin` to prevent double-initialization when hosts call `initialize()` more than once. Fixes compatibility with Elk Audio's Sushi host, which calls `initialize()` twice. Without this guard, the second call would re-add buses and re-register parameters, causing errors. Thanks to [@nyboer](https://github.com/nyboer) for reporting. ([#4](https://github.com/shakfu/gen-dsp/issues/4))

## [0.1.17]

### Added

- **`--inputs-as-params`** -- New CLI flag to remap gen~ signal inputs to plugin parameters. In gen~, all external inputs are signal-rate `in` objects with no distinction between audio and control data. This flag intercepts specified inputs and exposes them as host-visible parameters instead, allowing patches like `fm_bells` (where `in 1`/`in 2` are pitch/ratio, not audio) to be classified as instruments/generators rather than effects. Two forms: bare `--inputs-as-params` (remap all inputs) or `--inputs-as-params carrier "c/m ratio"` (remap specific inputs by name from `gen_kernel_innames[]`). Supported on all 11 platforms. See [docs/inputs_as_params.md](docs/inputs_as_params.md).

- **Parser: input name extraction** -- `ExportInfo` now includes `input_names` parsed from `gen_kernel_innames[]` in gen~ exports, enabling name-based input remapping.

- **gen~ export examples** -- Two example gen~ exports in `examples/gen_export/`: `fm_bells` (2in/2out stereo effect, 3 params, no buffers) and `slicer` (1in/1out mono effect with `Data` member buffer).

- **`gen-export-examples` Makefile targets** -- New targets to build example exports for all platforms: `gen-export-<name>-<platform>` for individual combos (e.g. `make gen-export-slicer-clap`), `gen-export-<name>` for all platforms per export, and `gen-export-examples` for the full matrix (2 exports x 11 platforms). Buffer flags applied automatically per export.

- **Parser tests for example exports** -- Test coverage for `fm_bells` and `slicer` parsing, including `Data` member buffer detection.

### Fixed

- **Parser buffer detection for `Data` member variables** -- gen~ exports using the `Data m_XXX;` member pattern (e.g. slicer's `m_storage_3`) were missed by the buffer detector because all `m_`-prefixed identifiers were excluded. Added a second detection strategy that finds `Data` member declarations and extracts the user-facing buffer name from `.reset("name", ...)` calls. Internal members (`m_delay_*`, `__m_*`) remain correctly excluded.

## [0.1.16]

### Added

- **Web Audio (AudioWorklet + WASM) backend** -- New `webaudio` platform compiles gen~ exports and graph sources to WebAssembly via Emscripten (`emcc`). Output: `.wasm` + `processor.js` (AudioWorkletProcessor with Emscripten glue concatenated at build time) + `index.html` (demo page with parameter sliders). Make-based build (direct `emcc` invocation). Follows standard header isolation pattern with `_ext_webaudio.cpp` (genlib side) and `gen_ext_webaudio.cpp` (Emscripten bridge exporting `wa_create`, `wa_destroy`, `wa_perform`, param accessors via `EMSCRIPTEN_KEEPALIVE`). WASM binary is fetched in the main thread and transferred to the AudioWorklet via `postMessage` to avoid AudioWorkletGlobalScope environment detection issues. Generated Makefile includes `make serve` target for local browser testing. Graph adapter support included (`_makefile_webaudio` in `adapter.py`). Platform key: `"webaudio"`. No buffer loading support yet (browser async file I/O deferred to follow-up).

- **`make graph-example-webaudio`** -- Dev Makefile target that builds a Web Audio demo from a graph source (defaults to `fm_synth.gdsp`). Output includes a working `index.html` with `make serve` for browser playback.

### Changed

- **`list_cmake_platforms()` registry query** -- New helper in `platforms/__init__.py` derives CMake-based platform names dynamically via `issubclass(cls, CMakePlatform)`, replacing hardcoded sets. CLI help text and `ProjectConfig` comments updated to avoid enumerating specific platforms.

- **`adapter.py`: merged split dispatch dict** -- The misleading `cmake_platforms` / `make_platforms` split in `generate_graph_build_file()` is now a single `_build_file_generators` dict, since the cmake/make distinction was irrelevant for dispatch (e.g. `max` was in `make_platforms` but called `_cmake_max`).

### Fixed

- **`GDSPCompileError` now consistently carries `line`/`col`** -- All expression AST nodes (`ASTNumber`, `ASTIdent`, `ASTBinExpr`, `ASTUnaryExpr`, `ASTCall`, `ASTDotAccess`, `ASTCompose`) now carry `line` and `col` fields populated from source tokens. Every `GDSPCompileError` raise site passes these through, enabling downstream consumers (e.g. dsp-graph's editor) to show inline error markers at the correct source location.

- **`validate_buffer_names()` regex recompiled every call** -- Hoisted to `C_IDENTIFIER_PATTERN` class constant on `GenExportParser`.

### Removed

- **Dead `"both"` platform mode** -- The `"both"` value was accepted by `ProjectConfig.validate()` and handled in `_generate_from_export()`, but was unreachable from the CLI (argparse `choices=list_platforms()` excluded it). It would also have silently overwritten same-named files across platforms. Removed the dead branches, stale comments, and unused import.

- **Dead `TemplateError` class** -- Defined in `errors.py` but never raised anywhere. Template-related failures use `ProjectError`.

## [0.1.15]

### Added

- **Graph API reference** -- New `docs/graph/api.md` covering every public symbol in `gen_dsp.graph`: DSL parsing, validation, compilation, optimization passes, simulation (`SimState`/`SimResult`), serialization, visualization, graph algebra, subgraph expansion, toposort, and the platform adapter functions. Intended as the stable library contract for downstream consumers such as dsp-graph.

- **`GraphValidationError`: documented `kind` field as stable public API** -- The class docstring now lists all 14 error-kind values (`"duplicate_id"`, `"dangling_ref"`, `"missing_delay_line"`, `"missing_buffer"`, `"missing_gate_route"`, `"gate_channel_range"`, `"control_audio_dep"`, `"control_rate_dep"`, `"cycle"`, etc.) with descriptions of `node_id`, `field_name`, and `severity`. Consumers can safely branch on `error.kind` and surface per-node highlighting without relying on string parsing.

- **Graph DSL: `graph_to_gdsp()` serializer** -- New `serialize.py` module and `graph_to_gdsp(graph)` function that round-trips a `Graph` object back to `.gdsp` source. Emits infix arithmetic, comparison operators, and named builtin calls; handles all node types including `BinOp`, `UnaryOp`, `Compare`, `BufRead`/`BufWrite`/`BufSize`, `DelayRead`/`DelayWrite`, `History`, `GateOut`/`GateRoute`, `SVF`, `Selector`, `Splat`, `Wave`, `Lookup`, `SampleRate`, and `NamedConstant`. Exported from `gen_dsp.graph`.

### Fixed

- **Graph DSL: recursive graph call raises compile error instead of infinite recursion** -- A graph whose body calls itself (or a graph shadowing a builtin of the same name, e.g. `graph phasor { ... ph = phasor(...) }`) now raises `GDSPCompileError("recursive graph reference: ...")` immediately instead of overflowing the Python call stack.

- **VST3: polyphonic variable block size crash** -- The VST3 template hardcoded `mMaxFrames = 1024` and never overrode `setupProcessing()` to capture the host's actual `maxSamplesPerBlock`. When the host requested block sizes larger than 1024 samples, per-voice scratch buffers overflowed, crashing the process. Now overrides `setupProcessing()` to store the host-provided max block size before `setActive()` allocates voice buffers.

- **CI: build-examples workflow used stale CLI syntax** -- The `gen-dsp init` subcommand was removed in 0.1.14 but the workflow still used it. Updated to the current `gen-dsp <source> -p <platform>` syntax. Also removed the non-existent `--shared-cache` flag (shared cache is the default; only `--no-shared-cache` exists).

## [0.1.14]

### Fixed

- **Graph: ChucK chugin naming** -- `_makefile_chuck()` in the graph adapter now capitalizes `lib_name` for `CHUGIN_NAME` and `-DCHUCK_EXT_NAME`, matching the gen~ export path (`ChuckPlatform._capitalize_name()`). Previously, a graph named `lowpass` produced `lowpass.chug` but ChucK's `@import "Lowpass"` expects `Lowpass.chug`.

- **Graph: `SampleRate` node with id `sr` caused C++ redefinition error** -- The compiler emits `float sr = self->sr;` unconditionally in the perform function, but a `SampleRate` node with id `sr` (created implicitly by the DSL `sr=` option) also emitted `float sr = sr;`, causing a redefinition. Now skips the redundant declaration when `node.id == "sr"`.

### Changed

- **CLI: default output to `build/`** -- Projects are now generated under `build/{name}_{platform}` instead of the current directory. Pass `-o` to override.

- **CLI: shared FetchContent cache on by default** -- CMake-based platforms (CLAP, VST3, LV2, SC) now use a shared OS-level cache (`~/Library/Caches/gen-dsp/fetchcontent/` on macOS) by default, so SDK downloads are reused across projects. Pass `--no-shared-cache` to disable. The old `--shared-cache` flag is replaced by `--no-shared-cache`.

- **Tests: replaced clean-rebuild tests with example builds** -- Removed 7 `test_build_clean_rebuild` tests (which just re-ran cmake from scratch, adding ~70s). Replaced `TestBuildFromGdspFile`/`TestBuildFromJsonFile` (trivial inline graphs) with `TestBuildGdspExamples`, which parametrizes over all 11 `examples/dsl/*.gdsp` files and builds each as both PD and CLAP with validation. This is what caught the `SampleRate` codegen bug above.

- **CLI: flat top-level command** -- The most common workflow is now `gen-dsp <source> -p <platform>` instead of `gen-dsp init <export> -n <name> -p <platform> -b`. Source type (gen~ export directory, `.gdsp` file, or `.json` graph file) is auto-detected. Name is inferred from source. Build runs by default (use `--no-build` to skip). The `init` subcommand is removed.

- **CLI: build by default** -- Projects are built immediately after generation. Pass `--no-build` to skip (reversed polarity from the old `--build`/`-b` flag).

- **CLI: `-p/--platform` is required** -- No more default platform. You must specify the target explicitly.

- **CLI: graph subcommands flattened** -- `gen-dsp graph compile` is now `gen-dsp compile`, `gen-dsp graph validate` is now `gen-dsp validate`, `gen-dsp graph dot` is now `gen-dsp dot`, and `gen-dsp graph simulate` is now `gen-dsp sim`.

- **CLI: `compile` is raw C++ only** -- The `-p/--platform` flag is removed from `compile`. To generate a platform project from a graph file, use the top-level command: `gen-dsp my.gdsp -p clap`.

- **CLI: chain mode is a subcommand** -- `gen-dsp init <dir> --graph chain.json` is now `gen-dsp chain <dir> --graph chain.json`.

### Added

- **Graph DSL (`.gdsp`)** -- New line-oriented DSL for defining DSP graphs that compiles to `gen_dsp.graph.Graph` objects. Pure Python tokenizer + recursive-descent parser + compiler in `src/gen_dsp/graph/dsl.py`. Supports all graph node types: arithmetic, oscillators, filters, delays, buffers, history feedback, control-rate annotations, destructuring assignment, named constants, multi-graph files with subgraph calls, and inline composition (`>>`, `//`). Public API: `parse()`, `parse_file()`, `parse_multi()`. See `docs/graph/dsl.md` for the full specification.

- **CLI: `.gdsp` file support** -- All graph subcommands (`compile`, `validate`, `dot`, `sim`) and the top-level command now accept `.gdsp` files directly, auto-detected by file extension. JSON remains supported.

- **GDSP examples** -- 11 example `.gdsp` files in `examples/dsl/` covering stereo gain, feedback delay, filtered delay, FM synthesis, noise gate, allpass reverb, wavetable, signal routing, subtractive synth, polyphonic voice, and control-rate parameter smoothing.

- **Sublime Text syntax highlighting** -- Syntax definition for `.gdsp` files at `docs/editors/sublime/GDSP.sublime-syntax` with scoping for all keywords, builtins, operators, and named constants.

## [0.1.13]

### Added

- **Examples: `--dot` flag** -- All graph examples (`examples/graph/*.py`) now accept `-d`/`--dot` to generate a Graphviz DOT graph as PDF. Works without `-p`/`--platform`; output directory defaults to `.` unless `-o` is given.

- **Graph: ADSR envelope node** -- `ADSR` node type for attack-decay-sustain-release envelope generation with gate-triggered edge detection, linear ramp phases (times in ms), retrigger from current level, and min 1-sample clamp to avoid division by zero. Full support across compile (C++ codegen), simulate (Python), optimize (stateful -- never folded), and visualize (DOT)

- **Graph: MIDI wiring in graph project path** -- `_generate_from_graph()` now runs `detect_midi_mapping()` and passes `midi_defines` to `generate_graph_build_file()`, enabling auto-detection of MIDI gate/freq/vel params for graph-based projects (e.g., fm_synth with `gate` + `freq` params generates CLAP/VST3 with MIDI enabled)

- **Graph: Gate and Selector routing nodes** -- three new node types for multi-channel signal routing, matching gen~ `gate` and `selector` operators

  - `GateRoute` (1-to-N demux): routes a single input to one of N output channels based on a 1-based index (0 = mute all); container node paired with `GateOut` satellites

  - `GateOut`: reads one channel from a `GateRoute`, outputting the signal when selected or 0.0 otherwise

  - `Selector` (N-to-1 mux): selects one of N inputs based on a 1-based index (0 = zero output); uses `list[Ref]` for variable-arity inputs

  - Full support across all graph modules: C++ compilation, Python simulation, validation (gate consistency checks, channel range), optimization (constant folding, CSE, dead-code elimination), DOT visualization, and subgraph expansion

  - `list[Ref]` field iteration extended in 7 locations (`_deps.py`, `validate.py`, `optimize.py`, `subgraph.py`, `compile.py`, `visualize.py`) to support Selector's variable-arity inputs pattern

- **Graph: logical BinOp operators** -- `and`, `or`, `xor` added to BinOp (gen~ parity); `not` and `bool` added to UnaryOp

  - C++ codegen emits `(float)(a != 0.0f && b != 0.0f)` style expressions

  - Constant folding and simulation support included

- **Graph: batch 3 operators (27 ops)** -- adds reverse math, "p" comparisons, angle conversion, sample/ms conversion, decay coefficient, DSP safety, fast approximations, and buffer overdub to reach ~89% gen~ operator coverage

  - Reverse math: `rsub`, `rdiv`, `rmod` (BinOp) -- reverse-argument variants of sub/div/mod

  - "p" comparisons: `gtp`, `ltp`, `gtep`, `ltep`, `eqp`, `neqp` (BinOp) -- return input value when condition is true, 0 otherwise (distinct from Compare which returns 1/0)

  - Angle conversion: `degrees`, `radians` (UnaryOp)

  - Sample/ms conversion: `mstosamps`, `sampstoms` (UnaryOp) -- sample-rate dependent, cannot be constant-folded

  - Decay coefficient: `t60` (UnaryOp) -- `exp(-6.9078/(a*sr))`, sample-rate dependent; `t60time` -- inverse decay time estimation `-6.9078/(log(a)*sr)`

  - DSP safety: `fixdenorm`, `fixnan`, `isdenorm`, `isnan` (UnaryOp)

  - Fast approximations: `fastsin`, `fastcos`, `fasttan`, `fastexp` (UnaryOp), `fastpow` (BinOp) -- C++ uses Bhaskara I (sin/cos), Schraudolph's method (exp), `exp2f(b*log2f(a))` (pow); simulation uses exact math

  - `Splat` node type: buffer overdub (`buf[idx] += value`), same pattern as BufWrite but additive

  - Full support across all modules: codegen, simulation, validation, optimization (constant folding with sr-dependent exclusions, dead-code elimination), DOT visualization

- **Graph: new examples** -- four new example scripts demonstrating expanded graph vocabulary

  - `waveshaper.py` -- lookup table waveshaping with `Lookup`, `Buffer`, `Slide`, `Scale`, `fixdenorm`

  - `allpass_reverb.py` -- Schroeder-style reverb with `Allpass`, `DCBlock`, `t60`, `mstosamps`, `fixdenorm`, `rsub`

  - `signal_router.py` -- signal routing with `GateRoute`/`GateOut` (1-to-N demux) and `Selector` (N-to-1 mux)

  - `fm_synth.py` -- two-operator FM synthesis with `Cycle` wavetable oscillators and `Phasor`

- **Graph frontend subpackage** (`gen_dsp.graph`) -- enables testing gen-dsp's platform backends without needing gen~ exports by defining DSP graphs in Python/JSON and compiling them to C++; available via `pip install gen-dsp[graph]`

  - Pydantic-based graph model with 42 node types (BinOp, SinOsc, OnePole, DelayLine, Buffer, SVF, Biquad, GateRoute, GateOut, Selector, etc.)

  - `compile_graph()`: compiles Graph to standalone C++ (no genlib dependency)

  - `validate_graph()`: checks graph connectivity and type correctness

  - `optimize_graph()`: dead-code elimination, constant folding

  - `simulate()`: runs graph in Python (requires numpy, `pip install gen-dsp[sim]`)

  - `series()`, `parallel()`, `split()`, `merge()` FAUST-style block diagram algebra combinators

  - `graph_to_dot()` / `graph_to_dot_file()` Graphviz visualization

  - Pydantic import guard: `gen_dsp.graph` raises clear error with install instructions when pydantic is missing; zero-dependency core path unaffected

- **`gen-dsp graph` CLI subcommand group** for graph frontend workflows

  - `gen-dsp graph compile <file>` -- compile graph JSON to C++

  - `gen-dsp graph validate <file>` -- validate graph connectivity

  - `gen-dsp graph dot <file>` -- generate Graphviz DOT visualization

  - `gen-dsp graph simulate <file>` -- simulate graph and write WAV output

- **`gen-dsp init --from-graph <file>`** -- create buildable plugin projects directly from graph JSON definitions

  - `ProjectGenerator.from_graph()` classmethod creates projects without gen~ exports

  - Simplified build files: no genlib.cpp, no json.c, no `gen/` subdirectory

  - Supported platforms: CLAP, VST3, AudioUnit, LV2, SuperCollider, Max, PureData, ChucK

  - Per-platform CMakeLists.txt/Makefile generated programmatically in Python

- **Graph frontend test suite** (`tests/graph/`) -- 644 tests covering models, compilation, validation, optimization, simulation, algebra, subgraphs, visualization, CLI, and adapter

  - All tests guarded with `pytest.importorskip("pydantic")`; simulation tests additionally require numpy

- **Graph frontend integration tests** (`tests/graph/test_integration.py`) -- 13 tests covering project structure for 8 platforms, manifest content, CLI `--from-graph` invocation, and end-to-end CLAP build from graph JSON

- **Graph frontend examples** (`examples/graph/`) -- 10 backend-agnostic examples covering all major node types; platform selectable via `-p` flag (stereo_gain, onepole, fbdelay, wavetable, smooth_gain, filter_chain, multirate_synth, noise_gate, chorus, subtractive_synth)

- **Graph frontend documentation** (`docs/graph/`) -- reference docs, graph representation design doc, and Pydantic vocabulary doc

### Changed

- **Graph: BufSize constant folding** -- `BufSize` nodes are now constant-folded to `Constant` nodes during optimization, since buffer sizes are static integers known at graph definition time. This eliminates a runtime struct field read and produces a float literal in generated code.

- `pyproject.toml`: added optional dependencies `graph = ["pydantic>=2.0"]` and `sim = ["pydantic>=2.0", "numpy>=1.24"]`; added pydantic and numpy to dev dependency group; added ruff per-file-ignores for `tests/graph/` (E402)

- `ProjectGenerator`: `export_info` now typed as `Optional[ExportInfo]` to support both gen~ export and graph frontend paths; `_graph` and `_manifest` attributes added with proper Optional typing

- `CLAUDE.md`: updated with graph frontend subpackage documentation, dual data flow diagram, and new conventions

### Fixed

- **ChucK: single-channel UGens produce no audio** -- `add_ugen_funcf` (multi-frame tick) is silently never called by ChucK for UGens with <=1 input and <=1 output. Fixed by conditionally registering `add_ugen_func` (single-sample `CK_DLL_TICK`) for single-channel UGens and `add_ugen_funcf` (`CK_DLL_TICKF`) only for multi-channel UGens. Affects both gen~ export and graph-compiled chugins.

- **Graph: ChucK build failures** -- graph-path ChucK projects failed to build due to two issues: (1) the generated makefile used `$$` for Make variable references, but since the makefile is emitted via Python f-string (not `string.Template`), `$$` passed through literally, causing Make syntax errors; fixed by using single `$`. (2) `wrapper_load_buffer` was declared in `_ext_chuck.h` and called in `gen_ext_chuck.cpp` but never defined in the graph-generated `_ext_chuck.cpp`; fixed by adding a stub returning -1 (graph-compiled code does not support runtime buffer loading).

- **Graph: PD build path** -- Graph-based PD projects now use wrapper interface pattern (`gen_ext_pd.cpp` + `_ext_pd.h`) consistent with all other platforms. Copies `pd-lib-builder/` and `m_pd.h` for graph builds. Existing gen~ export PD path unchanged.

- **Graph: Daisy, Circle, VCV Rack build paths** -- Graph-based projects now support Daisy, Circle, and VCV Rack platforms. Generates simplified Makefiles (no genlib sources), platform-specific `gen_ext_*.cpp` (no genlib memory init), and platform extras (plugin.json/SVG for VCV Rack, config.txt for Circle). Daisy/Circle graph paths skip `genlib_daisy.cpp`/`genlib_circle.cpp` since graph-compiled code uses standard C++ `new`/`delete`.

- **Graph: AU Info.plist generation** -- graph-path AU projects were missing Info.plist entirely (no `AudioComponents` dict, `CFBundlePackageType` was `APPL` instead of `BNDL`), causing CoreAudio and DAWs like Ableton Live to not discover the plugin. Fixed by generating Info.plist from the existing AU template and pointing CMake to it via `MACOSX_BUNDLE_INFO_PLIST`

- **AU: auval connection semantics for generators** -- generators (0 inputs) returned a stream format for non-existent input buses, causing auval to attempt an impossible AU-to-AU connection test. Fixed by returning `kAudioUnitErr_InvalidProperty` for `StreamFormat` Get/Set on input scope when `numInputs == 0`, consistent with `ElementCount` already returning 0

- **Graph: VST3 build failures** -- graph-path VST3 projects failed to configure and build due to missing `VERSION` in `project()` (required by VST3 SDK), missing `CMAKE_BUILD_TYPE Release` default (required by `fdebug.h`), missing platform entry point sources (`macmain.cpp`/`linuxmain.cpp`/`dllmain.cpp`), missing `target_link_libraries(sdk)` for SDK include paths, and missing `SMTG_CREATE_PLUGIN_LINK OFF`. Also added post-build fixes for moduleinfo.json and Info.plist on macOS for DAW compatibility

- **Graph: LV2 build failures** -- graph-path LV2 projects failed at the post-build bundle step because TTL metadata files (`manifest.ttl`, `<name>.ttl`) were not generated. Fixed by calling `Lv2Platform._generate_manifest_ttl()` and `_generate_plugin_ttl()` from `_generate_from_graph()`

## [0.1.12]

### Changed

- **VST3: `setState`/`getState` robustness** -- added magic header validation; `setState` now returns `kResultFalse` on empty/invalid streams (previously returned `kResultOk` and silently accepted garbage)

- **AU: `ClassInfo` state robustness** -- `CreateClassInfo` always writes magic header (even for 0-param plugins); `RestoreClassInfo` validates magic before reading params, returns `kAudioUnitErr_InvalidPropertyValue` on invalid data

### Added

- **CLAP: state save/restore extension** (`clap_plugin_state_t`) -- hosts can now save and recall plugin presets and session state

  - Stream helpers (`stream_write_all`/`stream_read_all`) handle partial reads/writes per CLAP spec

  - Passes all 4 clap-validator state tests (state-invalid, state-buffered-streams, state-reproducibility-basic, state-reproducibility-flush, state-reproducibility-null-cookies)

  - Validator results: 14 passed (up from 10), 6 skipped (preset-discovery + note-ports on non-MIDI plugins)

- **LV2: state save/restore extension** (`LV2_State_Interface`) -- hosts can now save and recall plugin presets and session state

  - Parameters serialized as `atom:Chunk` binary blob via `LV2_State_Store_Function`/`LV2_State_Retrieve_Function`

  - State property URI: `http://gen-dsp.com/plugins/state#params`

  - URID map extraction moved out of `MIDI_ENABLED` guard so it's always available for state

  - `state:interface` declared in plugin TTL; `state:` and `urid:` prefixes added to all LV2 TTL files

  - Gracefully degrades when host doesn't provide `urid:map` (state ops return error, plugin still instantiates)

- **State magic header** (`0x47445350` / "GDSP") across all four DAW plugin backends (CLAP, VST3, LV2, AU) -- rejects empty or invalid state data on load, ensuring save-load-save roundtrips produce byte-identical output

- **MIDI-to-CV monophonic note handling** for all four DAW plugin formats (CLAP, VST3, AudioUnit, LV2)

  - Auto-detects gen~ parameters named `gate`, `freq`/`frequency`/`pitch`, `vel`/`velocity` on 0-input (generator/instrument) plugins

  - Maps MIDI note-on/off events to `wrapper_set_param()` calls: gate (0/1), frequency (mtof or raw MIDI note), velocity (0-1 normalized)

  - Gate parameter is required for auto-detection; frequency and velocity are optional

  - CLI flags for explicit control: `--midi-gate <name>`, `--midi-freq <name>`, `--midi-vel <name>`, `--midi-freq-unit hz|midi`, `--no-midi`

  - All MIDI code guarded by `#ifdef MIDI_ENABLED` compile definitions -- zero overhead for effects

  - Shared detection logic in `core/midi.py` (`MidiMapping` dataclass, `detect_midi_mapping()`, `build_midi_defines()`)

- **Polyphonic voice allocation** for all four DAW plugin formats (CLAP, VST3, AudioUnit, LV2)

  - `--voices N` CLI flag sets compile-time voice count (default 1 = monophonic)

  - Shared `voice_alloc.h` header with round-robin allocation and oldest-steal when all voices are occupied

  - Each voice is an independent `GenState*` instance; outputs summed without normalization (matches hardware polysynth behavior)

  - Note-off matches by MIDI note number; stolen voices receive gate-off before reuse

  - Non-MIDI parameters (e.g. filter cutoff) broadcast to all voices; MIDI params (gate/freq/vel) routed per-voice

  - Per-voice scratch buffers allocated eagerly at plugin init; first voice renders directly into host buffer (zero-copy), remaining voices summed in

  - All polyphony code guarded by `#if NUM_VOICES > 1` -- zero overhead for monophonic plugins

  - Validation: `--voices > 1` requires MIDI to be enabled (errors with `--no-midi`)

  - **CLAP**: note port extension (`CLAP_EXT_NOTE_PORTS`), CLAP note events in both `process()` and `params_flush()`

  - **VST3**: event input bus, VST3 `NoteOnEvent`/`NoteOffEvent` handling in `process()`

  - **AudioUnit**: AU type changed from `augn` (generator) to `aumu` (music device) for MIDI-enabled instruments, raw MIDI bytes via `kMusicDeviceMIDIEventSelect`

  - **LV2**: `InstrumentPlugin` type, atom input port with `midi:MidiEvent` support, URID map feature for MIDI event type identification, `urid:map` required feature in TTL

- **Polyphony build integration tests** for all four DAW plugin formats -- verifies that `voice_alloc.h` and all `#if NUM_VOICES > 1` code paths compile cleanly across CLAP, VST3, AudioUnit, and LV2

## [0.1.11]

### Fixed

- **VST3: parameters not visible in hosts (e.g. Bitwig)** -- `RangeParameter` instances were created with `flags = 0` (`kNoFlags`), which tells VST3 hosts that parameters are not automatable and should not be exposed in the host UI or automation lanes. Fixed to `ParameterInfo::kCanAutomate`. CLAP and AU backends already had the correct flags (`CLAP_PARAM_IS_AUTOMATABLE`, `kAudioUnitParameterFlag_IsWritable`).

## [0.1.10]

### Changed

- **Refactoring: `CMakePlatform` intermediate base class** (`platforms/cmake_platform.py`) -- the 6 CMake-based platforms (AU, CLAP, VST3, LV2, SC, Max) now inherit from `CMakePlatform` instead of `Platform` directly. Shared `build()`, `clean()`, `get_build_instructions()`, and `resolve_shared_cache()` implementations eliminate ~60 lines of duplication. AU keeps its `build()` override (macOS guard), Max keeps `build()` (SDK setup) and `get_build_instructions()` (git clone step).

- **Refactoring: parameterized `_ext*.h` templates** -- the 8 identical 44-line `_ext_{platform}.h` header files (CLAP, VST3, LV2, SC, AU, VCV Rack, Daisy, Circle) are now generated from a single shared template (`templates/shared/gen_ext_h.template`) via `Platform.generate_ext_header()`. ChucK, Max, and PD retain their genuinely different headers. Removes ~350 lines of duplication.

- **Refactoring: extracted graph init logic from CLI** (`core/graph_init.py`) -- the 4 functions handling `--graph` chain/DAG initialization (~180 lines) moved from `cli.py` to `core/graph_init.py` with explicit parameters instead of `argparse.Namespace`. Functions: `resolve_export_dirs()`, `copy_and_patch_exports()`, `init_chain_linear()`, `init_chain_dag()`.

- **Refactoring: extracted `_build_with_cmake()` into `Platform` base class** -- the identical CMake configure+build sequence previously duplicated across 5 platforms (CLAP, VST3, LV2, SC, AU) is now a single 30-line method in `platforms/base.py`. AU and Max retain platform-specific pre-checks before delegating. Uses `self.name` for the `BuildResult.platform` field, eliminating hardcoded platform name strings.

- **Refactoring: extracted `_clean_build_dir()` into `Platform` base class** -- the identical `rm -rf build/` logic duplicated in 6 platforms (CLAP, VST3, LV2, SC, AU, Max) is now a 3-line method in `platforms/base.py`.

- **Refactoring: collapsed `templates/__init__.py`** -- replaced 274 lines of 22 repetitive getter/lister functions with a single generic `get_templates_dir(platform)` function plus 11 one-liner backward-compatible aliases. Removed all `list_*_templates()` functions (zero callers). Removed `get_max_templates_dir()` side effect (directory creation).

- **Refactoring: consolidated dual `GENEXT_VERSION`** -- removed the duplicate `GENEXT_VERSION = "0.8.0"` from `ProjectGenerator` in `core/project.py`. All references now use `Platform.GENEXT_VERSION` from `platforms/base.py` as the single source of truth.

- **Refactoring: `PluginCategory` enum** (`platforms/base.py`) -- replaced string-based plugin type detection across AU, LV2, and VCV Rack with a structured `PluginCategory` enum (`EFFECT`, `GENERATOR`). Each platform maps enum values to platform-specific strings via `_AU_TYPE_MAP`, `_LV2_TYPE_MAP`, `_VCR_TAG_MAP`. Factory method `PluginCategory.from_num_inputs()` centralizes the 0-inputs-means-generator logic.

- **Renamed `gen_buffer_max.h` to `max_buffer.h`** -- consistency with other platforms' buffer header naming convention (`{platform}_buffer.h`).

### Removed

- Dead `_detect_plugin_type()` methods from CLAP, VST3, LV2, and SuperCollider platforms (defined but never called)

- `_detect_plugin_type()` from VCV Rack and `_detect_au_type()` from AudioUnit (replaced by `PluginCategory` enum)

- 8 identical static `_ext_{platform}.h` template files (replaced by shared parameterized template)

### Added

- **Parametrized cross-platform tests** -- `TestCrossPlatformGeneration` class in `test_platforms.py` with 5 `@pytest.mark.parametrize` tests x 11 platforms = 55 new tests validating common invariants (directory creation, gen~ export copy, buffer header, build system file, buffer declarations)

- **Circle: DAG topology for multi-plugin mode (Phase 2)** -- the `--graph` flag now supports arbitrary directed acyclic graphs, lifting the Phase 1 linear-chain-only restriction

  - Fan-out: a single node's output can feed multiple downstream nodes (zero-copy, shared buffer)

  - Fan-in via mixer nodes: built-in `"type": "mixer"` node type combines multiple inputs with per-input gain parameters (weighted sum)

  - Topological sort (Kahn's algorithm) determines execution order for arbitrary DAGs

  - Per-edge buffer allocation with fan-out sharing -- edges from the same source reuse one buffer

  - Channel mismatch handling: zero-pad missing channels, truncate extras; mixer output channels = max of input channel counts

  - Mixer gain parameters controllable via USB MIDI CC (same mapping as gen~ node params)

  - Connection targeting: `["reverb", "mix:1"]` syntax routes to specific mixer input indices

  - Linear chains detected automatically and still use the simpler Phase 1 codegen path

  - New DAG kernel templates for both DMA and USB audio devices

  - Example DAG graph with fan-out and mixer:

    ```json
    {
      "nodes": {
        "reverb":  { "export": "gigaverb" },
        "delay":   { "export": "spectraldelayfb" },
        "mix":     { "type": "mixer", "inputs": 2 }
      },
      "connections": [
        ["audio_in", "reverb"],
        ["audio_in", "delay"],
        ["reverb",   "mix:0"],
        ["delay",    "mix:1"],
        ["mix",      "audio_out"]
      ]
    }
    ```

- **Graph data model: DAG support** (`src/gen_dsp/core/graph.py`)

  - `Connection` dataclass replacing raw tuples, with optional `dst_input_index` for mixer input targeting

  - `ChainNodeConfig` extended with `node_type` ("gen" / "mixer") and `mixer_inputs` count

  - `validate_dag()`: cycle detection (DFS), connectivity checks, mixer input count validation, MIDI validation

  - `topological_sort()`: Kahn's algorithm for execution ordering

  - `allocate_edge_buffers()`: per-edge buffer assignment with fan-out sharing

  - `resolve_dag()`: resolves gen~ nodes and constructs synthetic manifests for mixer nodes (with `gain_N` parameters)

  - `EdgeBuffer` dataclass for tracking buffer assignments

### Fixed

- **Test infrastructure: FetchContent stale cache** -- build/subbuild directories in the shared FetchContent cache are now cleaned at session start to prevent stale absolute paths from previous pytest temp directories causing CMake build failures

- **Test infrastructure: AU auval resilience** -- `_validate_au()` now verifies codesign success and retries auval with a longer sleep if CoreAudio component discovery is slow under load

## [0.1.9]

### Added

- **Circle: multi-plugin serial chain mode** -- new `--graph` flag on `gen-dsp init` enables chaining multiple gen~ plugins in series on a single Circle bare-metal kernel image

  - JSON graph file defines nodes (gen~ exports), connections (linear audio chain), and MIDI CC mapping

  - Phase 1 supports linear chains only (no fan-out, fan-in, or cycles); non-linear graphs rejected with clear errors

  - Compile-time graph: JSON consumed by Python at project-gen time, generates flat C code (no JSON parser on Pi)

  - Per-node wrapper shims (`_ext_circle_N.cpp/h`) with `#define` macros before `#include`-ing shared `_ext_circle_impl.cpp/h` -- avoids fragile per-target Make variable assignment through Circle's Rules.mk

  - Ping-pong scratch buffers for zero-copy inter-node audio routing

  - USB MIDI CC parameter control at runtime: each node gets a MIDI channel (auto-assigned or explicit), with CC-by-param-index (default) or explicit CC-to-param-name mapping

  - USB always linked in chain mode (even DMA audio boards need USB for MIDI)

  - Channel mismatch handling: scratch buffers sized to max channel count across all nodes; zero-padding for missing channels

  - All 14 board variants supported (I2S, PWM, HDMI, USB audio) with both DMA and USB audio chain templates

  - No buffer support in chain Phase 1 (`WRAPPER_BUFFER_COUNT=0`)

  - Example usage:

    ```bash
    gen-dsp init ./exports -n mychain -p circle --graph chain.json -o ./mychain
    ```

- **Graph data model** (`src/gen_dsp/core/graph.py`) -- pure data model for multi-plugin chain configurations

  - `ChainNodeConfig`, `GraphConfig`, `ResolvedChainNode` dataclasses

  - `parse_graph()`: JSON loading with validation (missing fields, bad types, invalid CC keys)

  - `validate_linear_chain()`: rejects fan-out, fan-in, cycles, missing audio_in/audio_out, bad MIDI values, unconnected nodes, reserved name collisions

  - `extract_chain_order()`: walks connections from audio_in to audio_out

  - `resolve_chain()`: parses exports, builds manifests, assigns default MIDI channels

- **CLI: `--graph` and `--export` flags** for `gen-dsp init`

  - `--graph <path>`: JSON graph file for multi-plugin chain mode (Circle only in Phase 1)

  - `--export <path>`: additional export path (repeatable) for explicit per-node export resolution

### Fixed

- **CLI: `--board` flag accepted for Circle platform** -- previously `--board` was only valid for Daisy; now accepts both `daisy` and `circle` with updated help text listing Circle board variants

- **AudioUnit: parameter default clamping** -- gen~ initial values that exceed the declared `[outputmin, outputmax]` range are now clamped before reporting to the host (e.g. gigaverb `revtime` init=11, max=1 now reports default=1.0 instead of 12.1). Matches the existing clamping in VST3 and CLAP backends.

- **Manifest: parameter defaults from gen~ initial values** -- `parse_params_from_export()` now extracts actual default values from gen~ exports by parsing `pi->defaultvalue` member variable references and looking up their initialization in `reset()`. Previously all defaults were set to `outputmin`, causing incorrect metadata in LV2 TTL files and any backend consuming `manifest.params`. Defaults are clamped to `[min, max]` to handle gen~ values that exceed the declared range.

## [0.1.8]

### Added

- **ChucK: `loadBuffer(name, path)` method** -- chugins can now load WAV audio files into gen~ internal buffers at runtime from ChucK scripts

  - Supports PCM 16-bit, 24-bit, and IEEE float 32-bit WAV files

  - Minimal WAV reader in `ChuckBuffer::loadWav()` (genlib side, no external dependencies)

  - Returns frame count on success, -1 on error

  - Example: `eff.loadBuffer("sample", "amen.wav")`

- **ChucK: runtime validation in build integration tests** -- all 4 build tests now load the compiled chugin in the ChucK VM and verify correct operation (previously only gigaverb had runtime validation)

  - Audio flow validation: feeds Noise (effects) or Phasor (position-controlled sample players) through the chugin and asserts non-zero energy in the output

  - Buffer loading validation: RamplePlayer test loads a WAV file via `loadBuffer()` and verifies audio playback from the internal gen~ buffer

  - Parameter metadata validation: verifies `numParams()` and `paramName()` return expected values

- **LV2: lilv-based runtime validation in build integration tests** -- all 4 build tests now instantiate the plugin via a custom C validator that uses the lilv API to load, connect ports, process 8 blocks of audio, and verify non-zero output energy

  - Validator compiled once from C source using `pkg-config lilv-0` and cached in `build/.lv2_validator/`

  - Validates port counts (audio in/out, control params), successful instantiation, and audio flow

  - Bundle copied to isolated temp directory to avoid lilv scanning noise

  - Gracefully skipped when `lilv-0` pkg-config is not available

- **SuperCollider: sclang + scsynth NRT runtime validation in build integration tests** -- all 4 build tests now compile a SynthDef via sclang and render audio via scsynth in non-realtime mode

  - Two-phase validation: sclang compiles the `.sc` class and builds a binary SynthDef, then scsynth renders NRT audio using the `.scx` plugin

  - Verifies: class compilation, UGen binary loading, audio processing with non-zero output energy

  - Custom OSC binary score generation from Python (no external dependencies)

  - sclang library config (`-l`) includes standard SCClassLibrary + custom class directory

  - Tool discovery: PATH > `SCLANG`/`SCSYNTH` env vars > standard macOS app bundle

  - Gracefully skipped when sclang, scsynth, or SCClassLibrary not available

- **PureData: build integration tests and runtime validation** -- new `test_pd.py` with 12 tests covering all 3 fixtures

  - Build tests: generate and compile PD externals (gigaverb, RamplePlayer, spectraldelayfb) plus clean/rebuild

  - Runtime validation: loads each compiled external in headless PD (`pd -nogui -verbose`) and verifies successful instantiation (no "couldn't create" errors)

  - Gated by `pd` availability on PATH

- **VCV Rack: headless runtime validation in build integration tests** -- all 3 build tests now load the compiled plugin in VCV Rack headless mode and verify correct operation

  - Plugin copied to isolated temp user dir (`--user <tmpdir>`) with minimal autosave patch that instantiates the module

  - `/dev/null` stdin causes Rack to load plugins, process the patch, then exit cleanly (~0.6s)

  - Log-based validation: asserts "Loaded plugin <slug>" present and "Could not create module" absent

  - Rack binary discovery: PATH > `RACK_APP` env var > well-known macOS app bundle paths

  - Gracefully skipped when VCV Rack is not installed

### Fixed

- **VCV Rack: plugin.json version** -- changed from `"1.0.0"` to `"2.0.0"` to match VCV Rack 2 ABI version (Rack rejects plugins with mismatched major version)

- **PureData: bundle `m_pd.h` in package** -- PureData externals can be built without a system PureData installation; the Pd API header is included in generated projects under `pd-include/` (overridable via `PDINCLUDEDIR`)

- **CMake: `FETCHCONTENT_BASE_DIR` cache fix** -- `GEN_DSP_CACHE_DIR` and `--shared-cache` now actually cache SDK build artifacts across runs; previously the normal `set()` was silently overridden by FetchContent's own `CACHE` variable, causing full SDK recompilation every build (e.g. VST3: 52s → 3s)

## [0.1.7]

### Fixed

- **CLAP: full clap-validator conformance** -- all non-skipped validator tests pass (10/10 passed, 10 skipped for unimplemented extensions)

  - Fixed macOS bundle structure: CLAP on macOS must be a proper bundle directory (`Contents/MacOS/`), not a flat shared library (was failing `dlopen` via `CFBundle`)

  - Fixed parameter queryability: gen state now created eagerly in factory function so `get_value()` works before activation

  - Fixed deactivate lifecycle: gen state kept alive through deactivate so parameters remain queryable (CLAP spec requires this)

  - Fixed parameter default clamping: gen~ initial values may exceed declared range

- **VST3: full SDK validator conformance** -- all 47 validator tests pass (was crashing during Silence Flags test for multi-channel plugins)

  - Fixed bus speaker arrangements: use correct channel count from gen~ export instead of always kStereo (caused buffer overrun crash for plugins with != 2 channels, e.g. spectraldelayfb 3in/2out)

  - Fixed parameter unitId: changed `RangeParameter` unitId from `(ParamID)i` to `0` (kRootUnitId) so parameters reference the root unit instead of nonexistent unit IDs

  - Fixed parameter default clamping: gen~ initial values may exceed declared `[outputmin, outputmax]` range (e.g. gigaverb revtime init=11, max=1), causing out-of-range normalized defaults

- **AudioUnit: full `auval` conformance** -- comprehensive rewrite of `gen_ext_au.cpp` to pass Apple's `auval -v` validation tool

  - Manufacturer code changed from `gdsp` to `Gdsp` (Apple requires at least one non-lowercase character in OSType)

  - Added `version` integer to Info.plist AudioComponents dict (required for CoreAudio component registration)

  - Added property listener support: `AddPropertyListener`, `RemovePropertyListenerWithUserData` with tracked callbacks and `FirePropertyChanged()` on `MaxFramesPerSlice` change

  - Added `PresentPreset` property (get/set current preset name and number)

  - Added `ClassInfo` state save/restore via CFDictionary with version, component description, name, and parameter data blob

  - Added `MakeConnection` property for AU-to-AU input pulling via `AudioUnitRender`

  - Added `AddRenderNotify` / `RemoveRenderNotify` selector stubs

  - Fixed parameter retention across `Reset` and `Initialize` (save/restore cycle)

  - Fixed channel validation in `SetStreamFormat` to reject mismatched channel counts (prevents buffer overflows during render)

  - Fixed `Latency` / `TailTime` scope checking (only valid for `kAudioUnitScope_Global`)

  - Fixed NULL `mData` crash in render: host may pass NULL `AudioBufferList.mData` expecting plugin to provide buffers

  - Gen state now created eagerly in factory function (parameter names available before `Initialize`)

  - `MaxFramesPerSlice` change while initialized now recreates gen state with parameter save/restore

### Added

- **VST3 SDK validator in build integration tests** -- all 4 VST3 build tests now run the SDK `validator` tool after compilation to verify conformance

  - Validator binary built once per session from SDK hosting examples (persistent cache in `build/.vst3_validator/`)

  - Reuses shared FetchContent SDK source to avoid duplicate downloads

  - Gracefully skipped if validator build fails

- **`auval` validation in AU build integration tests** -- all 4 AU build tests now run `auval -v` after compilation to verify conformance

  - Component copied to `~/Library/Audio/Plug-Ins/Components/` for CoreAudio discovery, cleaned up after validation

  - Gated by `auval` availability on PATH

- **clap-validator in CLAP build integration tests** -- all 4 CLAP build tests now run `clap-validator validate` after compilation

  - Validator binary built once per session from clap-validator Rust source (persistent cache in `build/.clap_validator/`)

  - Gated by `cargo` availability on PATH

## [0.1.6]

### Added

- **Manifest IR** (`src/gen_dsp/core/manifest.py`) -- front-end-agnostic intermediate representation decoupling parsing from platform generation

  - `Manifest` dataclass: `gen_name`, `num_inputs`, `num_outputs`, `params`, `buffers`, `source`, `version` with JSON/dict serialization

  - `ParamInfo` dataclass: `index`, `name`, `has_minmax`, `min`, `max`, `default` (replaces duplicated SC/LV2 `ParamInfo`)

  - `parse_params_from_export()`: consolidated parameter parsing regex (was duplicated in SC and LV2)

  - `manifest_from_export_info()`: builds a Manifest from a parsed gen~ ExportInfo

- **`gen-dsp manifest` CLI command** -- emits the parsed Manifest as JSON to stdout without generating a project

  ```bash
  gen-dsp manifest ./path/to/export [--buffers ...]
  ```

- **`manifest.json` emitted to project root** on every `gen-dsp init` -- machine-readable provenance file describing I/O, parameters, buffers, and tool version

- Parameter metadata now available to all 11 platform backends via `manifest.params` (previously only SC and LV2 parsed params)

### Changed

- **`Platform.generate_project()` signature**: `(export_info, output_dir, lib_name, buffers, config)` -> `(manifest, output_dir, lib_name, config)` -- buffers moved into Manifest

- All 11 platform implementations updated to accept `Manifest` instead of `ExportInfo` + `buffers`

- SC and LV2 backends no longer re-parse gen~ `.cpp` for parameter metadata; they consume `manifest.params` directly

- LV2 TTL `lv2:default` now uses `ParamInfo.default` (was hardcoded to `output_min`)

### Removed

- Duplicated `ParamInfo` dataclass from `platforms/supercollider.py` and `platforms/lv2.py`

- Duplicated `_PARAM_BLOCK_RE` regex from both files

- Duplicated `_parse_params()` method from both platform classes

## [0.1.5]

### Added

- **Circle (Raspberry Pi bare metal) platform support** with Make-based cross-compilation

  - Generates bare-metal kernel images (`.img`) for Raspberry Pi Zero through Pi 5 using the [Circle](https://github.com/rsta2/circle) C++ framework (no OS)

  - 14 board variants via `--board` flag covering 4 audio output types:

    - **I2S**: `pi0-i2s`, `pi0w2-i2s`, `pi3-i2s`, `pi4-i2s`, `pi5-i2s` (external DAC: PCM5102A, PCM5122, etc.)

    - **PWM**: `pi0-pwm`, `pi0w2-pwm`, `pi3-pwm`, `pi4-pwm` (built-in 3.5mm headphone jack)

    - **HDMI**: `pi3-hdmi`, `pi4-hdmi`, `pi5-hdmi` (HDMI audio output)

    - **USB**: `pi4-usb`, `pi5-usb` (USB DAC / audio interface)

  - Cross-compilation: `arm-none-eabi-gcc` (32-bit Pi Zero) or `aarch64-none-elf-gcc` (64-bit Pi 3/4/5)

  - Custom genlib runtime (`genlib_circle.cpp`) with heap-backed bump allocator (16MB pool)

  - Universal sample conversion via `GetRangeMin()`/`GetRangeMax()` works across all audio device types

  - DMA-based audio devices (I2S, PWM, HDMI) share one template; USB gets a separate template with `CUSBHCIDevice` init

  - GNU Make `override` directives ensure project RASPPI/AARCH/PREFIX take precedence over Circle's `Config.mk`

  - Circle SDK auto-cloned and built on first use (`git clone --depth 1 --branch Step50.1`)

  - SDK resolution priority: `CIRCLE_DIR` env var > `GEN_DSP_CACHE_DIR` env var > OS-appropriate cache path

  - Boot partition `config.txt` generated with audio-device-specific settings

  - `cmath` shim header included in generated projects -- Circle's `Rules.mk` adds `-nostdinc++` which strips C++ standard library include paths; the shim wraps `<math.h>` so genlib's `#include <cmath>` resolves correctly

  - Compiler prerequisite check: `ensure_circle()` verifies `aarch64-none-elf-gcc` is on PATH before attempting SDK clone/build, with download instructions pointing to ARM GNU Toolchain

  - 32-bit float signal processing (`GENLIB_USE_FLOAT32`)

  - Buffer support via `CircleBuffer` class (same pattern as other backends)

  - Platform key: `"circle"`, default board: `pi3-i2s`

## [0.1.4]

### Added

- **Per-platform documentation guides** in `docs/backends/`

  - 11 standalone guides (one per DSP target): puredata, max, chuck, audiounit, clap, vst3, lv2, supercollider, vcvrack, daisy, circle

  - Each guide covers prerequisites, quick start, architecture (header isolation, signal format, plugin type detection), parameters, buffers, build details (SDK versions, compile flags, shared cache), install paths, and troubleshooting

  - FetchContent-based platforms (CLAP, VST3, LV2, SC) document `FETCHCONTENT_SOURCE_DIR_<NAME>` for using a pre-existing local SDK

- **Platform guides link table** in README cross-platform support section

- **Cross-platform build examples workflow** (`build-examples.yml`) with `fail-fast: false`

  - Matrix of 9 platforms x 3 OSes (macOS, Linux, Windows) with appropriate exclusions

  - All platform builds now pass on all supported OSes: macOS (all 9), Linux (all except AU), Windows (CLAP, VST3, SC)

  - FetchContent SDK cache shared across runs via `actions/cache` and `GEN_DSP_CACHE_DIR`

### Changed

- **README condensed** from ~745 to ~480 lines by replacing verbose per-platform sections with compact summaries linking to the detailed guides

  - Removed duplicated plugin details, API docs, and comparison tables (now in individual guides)

  - Each platform section retains a quick start snippet and one-line description

### Fixed

- **Windows: UTF-8 encoding** across all file I/O operations (14 source files)

  - Python defaults to cp1252 on Windows; explicit `encoding="utf-8"` on every `read_text()`/`write_text()` call prevents decode errors on gen~ exports

- **Windows: CMake backslash path escaping** in FetchContent cache paths

  - `GEN_DSP_CACHE_DIR` on Windows produces backslash paths (e.g. `D:\a\...`) which CMake 3.31's `cmake_language(EVAL)` inside FetchContent re-parses as escape sequences (`\a` = invalid escape)

  - Fixed with `file(TO_CMAKE_PATH ...)` in all 4 CMake templates (CLAP, VST3, LV2, SC) to normalize env var paths to forward slashes

  - Python-side `Path.as_posix()` for baked-in `--shared-cache` paths

- **Windows: CLAP designated initializers** require C++20 under MSVC

  - MSVC enforces strict C++20 requirement for `.field = value` syntax; GCC/Clang accept it as a C++17 extension

  - CLAP CMake template bumped from C++17 to C++20

- **Linux: PureData `t_sample` typedef conflict and `exp2` overload ambiguity**

  - Added `-DGENLIB_USE_FLOAT32 -DWIN32 -DGENLIB_NO_DENORM_TEST` to PD Makefile `forLinux` section, matching all other platforms

  - `GENLIB_USE_FLOAT32` resolves `t_sample` double-vs-float mismatch; `WIN32` suppresses genlib's inline `exp2`/`trunc` that conflict with system math headers on Linux

- **macOS: PureData CI builds** now download `m_pd.h` and set `PDINCLUDEDIR` since PureData is not pre-installed on CI runners

## [0.1.3]

### Added

- **GitHub Actions CI workflow** with 3 jobs: `lint` (ruff + mypy), `test` (unit tests on Python 3.10 + 3.12), `build` (full C++ compilation integration tests on Ubuntu + macOS)

  - FetchContent SDK cache persisted across runs via `actions/cache`

  - ARM cross-compiler (`gcc-arm-none-eabi`) installed on Linux for Daisy build tests

  - All 10 platforms covered across the two runners (AU macOS-only, Daisy Linux-only, rest on both)

- **Preliminary Windows support** in CMake templates for CLAP, LV2, SuperCollider, and VST3

  - MSVC-compatible compiler flags (`/wd4101 /wd4244`) alongside GCC/Clang `-Wno-*` flags

  - Windows install paths: `%COMMONPROGRAMFILES%/CLAP`, `%APPDATA%/LV2`, `%LOCALAPPDATA%/SuperCollider/Extensions`

  - Correct binary suffixes: `.dll` for LV2, `.scx` for SuperCollider on Windows

- **Daisy (Electrosmith) embedded platform support** with Make-based cross-compilation

  - Generates Daisy Seed firmware binaries (`.bin`) from gen~ exports for the STM32H750-based audio platform

  - First cross-compilation target: requires `arm-none-eabi-gcc` (ARM GCC toolchain)

  - Custom genlib runtime (`genlib_daisy.cpp`) replaces standard `genlib.cpp` with two-tier bump allocator:

    - SRAM pool (~450KB, fast) allocated at init; SDRAM pool (64MB, `.sdram_bss` section) for overflow

    - No-op `free` (bump allocator never frees individually); no heap fragmentation

  - libDaisy auto-cloned and built on first use via `git clone --recurse-submodules --depth 1` (pinned to v7.1.0)

  - SDK resolution priority: `LIBDAISY_DIR` env var > `GEN_DSP_CACHE_DIR` env var > OS-appropriate cache path

  - Non-interleaved audio callback matches gen~ directly (zero-copy for stereo)

  - Auto-maps `min(gen_channels, 2)` hardware channels; extra gen~ I/O uses scratch buffers

  - 32-bit float signal processing (`GENLIB_USE_FLOAT32`)

  - v1 targets Daisy Seed only (2in/2out stereo, no built-in controls); board targets (Pod, Patch, etc.) can be added later

  - Parameters retain gen~ defaults; users modify `gen_ext_daisy.cpp` to add ADC reads for knobs/CV

  - Buffer support via `DaisyBuffer` class (same pattern as other backends)

  - Platform key: `"daisy"`

### Changed

- **Build instructions modernized** to use `cmake -B build && cmake --build build` instead of `mkdir -p build && cd build && cmake .. && cmake --build .` across all CMake-based platforms (AU, CLAP, VST3, LV2, SC) and Makefile example targets

### Fixed

- Ambiguous variable name `l` in list comprehensions (`tests/test_cli.py`, `tests/test_daisy.py`) flagged by ruff E741

- Ruff formatting inconsistencies in `cli.py`, `daisy.py`, `test_daisy.py`

## [0.1.2]

### Added

- **VCV Rack module platform support** with Make-based build system

  - Generates VCV Rack plugins (`plugin.dylib`/`.so`/`.dll`) from gen~ exports

  - Uses the Rack SDK's Makefile-based build (`plugin.mk`); requires `RACK_DIR` env var

  - Per-sample processing: gen~'s `perform()` called with `n=1` for zero-latency (VCV Rack's `process()` runs once per sample)

  - Voltage scaling: gen~ audio [-1, 1] mapped to VCV standard +/-5V; parameters map directly (gen~ min/max = knob min/max)

  - Parameter metadata (names, ranges) queried from gen~ at module construction time via temporary state

  - Auto-generates `plugin.json` manifest with module slug, tags (`Effect` vs `Synth Voice`), and brand info

  - Auto-generates minimal dark panel SVG sized to component count (6/10/16/24 HP)

  - Auto-layout widget: screws at corners, knobs for params, ports for I/O, arranged in columns (max 9 per column)

  - Auto-detects effect vs generator from input count

  - 32-bit float signal processing (`GENLIB_USE_FLOAT32`)

  - Buffer support via `VcvrackBuffer` class (same pattern as LV2/SC/etc.)

  - Cross-platform: macOS, Linux, Windows

  - Platform key: `"vcvrack"`

- **SuperCollider UGen platform support** with CMake-based build system

  - Generates cross-platform SC UGens (`.scx` on macOS, `.so` on Linux) from gen~ exports

  - SuperCollider plugin interface headers fetched via CMake FetchContent (URL tarball, pinned to Version-3.13.0)

  - Uses `FetchContent_Populate` with manual include dirs (`plugin_interface/`, `common/`) since we only need headers

  - UGen struct extends SC's `Unit`, holds opaque `GenState*`; registered via `fDefineUnit()` with capitalized name

  - Input layout: audio inputs first (0..N-1), then parameters (N..N+P-1) as control-rate via `IN0()`

  - Zero-copy audio: SC's `IN()`/`OUT()` return `float*` buffers passed directly to gen~'s `float**` (`GENLIB_USE_FLOAT32`)

  - Generates `.sc` class file at project-gen time with parameter names/defaults parsed from gen~ exports

  - `.sc` class extends `MultiOutUGen` (num_outputs > 1) or `UGen` (single output); includes `checkInputs` for audio-rate validation

  - Auto-detects effect vs generator from input count

  - Ad-hoc code signing on macOS; cross-platform install targets (macOS + Linux)

  - No vendored dependencies -- first configure requires network access, cached afterward

  - Platform key: `"sc"`

## [0.1.1]

### Added

- **LV2 plugin platform support** with CMake-based build system

  - Generates cross-platform `.lv2` plugin bundles from gen~ exports

  - Header-only LV2 C API (ISC licensed), fetched via CMake FetchContent (pinned to v1.18.10)

  - Uses `FetchContent_Populate` (not `MakeAvailable`) since LV2 uses Meson, not CMake

  - Port-based I/O model: individual `float*` per port, collected into arrays and passed to `wrapper_perform()`

  - TTL metadata files (`manifest.ttl`, `<name>.ttl`) generated in Python at project-gen time with real parameter names and ranges parsed from gen~ export code

  - 32-bit float signal processing (`GENLIB_USE_FLOAT32`)

  - Auto-detects `EffectPlugin` vs `GeneratorPlugin` from input count

  - Plugin URI: `http://gen-dsp.com/plugins/<lib_name>`

  - Port layout: control params first (indices 0..N-1), then audio inputs, then audio outputs

  - `.lv2` bundle directory assembled via CMake post-build commands (binary + 2 TTL files)

  - Ad-hoc code signing on macOS; cross-platform install targets (macOS + Linux)

  - `_sanitize_symbol()` ensures parameter names are valid LV2 symbols (C identifiers)

  - No vendored dependencies -- first configure requires network access, cached afterward

- **Shared FetchContent cache** for CLAP, VST3, and LV2 backends

  - `--shared-cache` flag on `gen-dsp init` bakes an OS-appropriate cache path into CMakeLists.txt so multiple projects share one SDK download

  - `GEN_DSP_CACHE_DIR` environment variable support in all generated CMakeLists.txt for build-time override (highest priority, no init flag needed)

  - Cache paths: `~/Library/Caches/gen-dsp/fetchcontent/` (macOS), `$XDG_CACHE_HOME/gen-dsp/fetchcontent/` (Linux), `%LOCALAPPDATA%/gen-dsp/fetchcontent/` (Windows)

  - Both mechanisms are opt-in; default behavior (project-local downloads) is unchanged

  - Warning emitted when `--shared-cache` is used with non-CMake platforms (pd, max, chuck, au)

  - Development Makefile exports `GEN_DSP_CACHE_DIR` so `make example-clap`/`example-vst3`/`example-lv2` share the test fixture cache automatically

- **VST3 plugin platform support** with CMake-based build system

  - Generates cross-platform `.vst3` plugin bundles from gen~ exports

  - Steinberg VST3 SDK (`SingleComponentEffect`) fetched via CMake FetchContent (pinned to `v3.7.9_build_61`)

  - Zero-copy audio processing: VST3's non-interleaved `channelBuffers32[channel][sample]` matches gen~'s `float**` exactly

  - 32-bit float signal processing (`GENLIB_USE_FLOAT32`)

  - Auto-detects `Fx` (effect) vs `Instrument|Synth` from input count

  - Deterministic 128-bit FUID from MD5 of `com.gen-dsp.vst3.<lib_name>`

  - Parameters exposed as `RangeParameter` with real min/max/default; normalized-to-plain conversion in process

  - State save/restore via `IBStreamer` binary serialization

  - Platform entry points: `macmain.cpp` (macOS), `linuxmain.cpp` (Linux), `dllmain.cpp` (Windows)

  - Ad-hoc code signing on macOS; cross-platform support (macOS + Linux + Windows)

  - GPL3/proprietary dual license (users needing proprietary license must obtain from Steinberg)

- **CLAP plugin platform support** with CMake-based build system

  - Generates cross-platform `.clap` plugin files from gen~ exports

  - Header-only CLAP C API (MIT licensed), fetched via CMake FetchContent (pinned to v1.2.2)

  - Zero-copy audio processing: CLAP's non-interleaved `data32[channel][sample]` matches gen~'s `float**` exactly

  - 32-bit float signal processing (`GENLIB_USE_FLOAT32`)

  - Auto-detects `audio_effect` vs `instrument` from input count

  - Extensions: `audio-ports` (I/O port info), `params` (full parameter interface with automation)

  - Plugin ID: `com.gen-dsp.<lib_name>`

  - Ad-hoc code signing on macOS; cross-platform install targets (macOS + Linux)

  - No vendored dependencies -- first configure requires network access, cached afterward

- **AudioUnit (AUv2) platform support** with CMake-based build system

  - Generates macOS `.component` bundles from gen~ exports

  - Raw AUv2 C API (`AudioComponentPlugInInterface`) -- no Apple AudioUnitSDK dependency

  - Only requires system frameworks: AudioToolbox, CoreFoundation, CoreAudio

  - 32-bit float signal processing (`GENLIB_USE_FLOAT32`)

  - Auto-detects `aufx` (effect) vs `augn` (generator) from input count

  - Full AU property dispatch: StreamFormat, ParameterList/Info, MaxFramesPerSlice, ElementCount, Latency, TailTime, SupportedNumChannels, FactoryPresets

  - Render callback input pull for effects; direct output for generators

  - Ad-hoc code signing via CMake post-build step

  - 4-char subtype derived from lib name; manufacturer code `gdsp`

  - Buffer support via `AuBuffer` class (same pattern as ChucK)

- **ChucK chugin platform support** with make-based build system

  - Generates ChucK chugins (.chug) from gen~ exports

  - 32-bit float signal processing (matches ChucK's `SAMPLE = float`)

  - Multi-channel I/O via `CK_DLL_TICKF` with per-frame deinterleave/interleave

  - Generic `param(string, float)` setter and `param(string)` getter for runtime parameter control

  - `info()` and `reset()` methods on the chugin class

  - Buffer support via `ChuckBuffer` class (allocated, zero-filled)

  - Bundled `chugin.h` header -- no external ChucK SDK dependency needed

  - Platform-specific makefiles for macOS (`makefile.mac`) and Linux (`makefile.linux`)

  - Workaround for genlib `exp2`/`trunc` redefinition conflicts with modern C++ stdlib

  - Capitalized class name follows ChucK convention (e.g. `Gigaverb`, not `gigaverb`)

- Integration tests for ChucK: build compilation and ChucK runtime load verification

- Makefile targets for generating example plugins: `example-pd`, `example-max`, `example-chuck`, `example-au`, `example-clap`, `example-vst3`, `example-lv2`, `examples`

  - Configurable via `FIXTURE`, `NAME`, and `BUFFERS` variables

### Fixed

- **Parser bug**: `_find_main_files()` filtered by absolute path (`"gen_dsp" not in str(f)`), which excluded all `.cpp` files when the project directory contained "gen_dsp". Fixed to check only the file's parent directory name (`f.parent.name != "gen_dsp"`)

- **PD template filename mismatch**: template file `gen_ext.cpp` was renamed to `gen_dsp.cpp` to match what `puredata.py` and the Makefile template expect

### Changed

- **Strict mypy compliance** across all platform modules

  - `Platform.extension` changed from class attribute to `@property @abstractmethod` so subclass `@property` overrides are type-safe

  - `generate_project()` `config` parameter typed as `Optional[ProjectConfig]` in base class and all 7 platform subclasses

  - `run_command()` return type narrowed to `CompletedProcess[str]`

  - Fixed `process.stdout` iteration guard in verbose mode

  - Fixed variable shadowing in CLI error reporting loop

- **Platform registry refactor** for easier addition of new backends

  - Added `PLATFORM_REGISTRY` dict in `platforms/__init__.py` for dynamic platform lookup

  - New helper functions: `get_platform()`, `get_platform_class()`, `list_platforms()`, `is_valid_platform()`

  - Adding a new platform now requires only 3 steps (create class, import, add to registry)

  - Eliminated hardcoded platform selection in `builder.py`, `project.py`, and `cli.py`

- Extracted common code to `Platform` base class

  - `generate_buffer_header()` - shared buffer header generation

  - `run_command()` - shared subprocess execution with output streaming

  - `get_build_instructions()` - returns platform-specific build commands for CLI output

- CLI platform choices now dynamically populated from registry

- Reduced code duplication in platform implementations (~100 lines removed)

### Added

- `ADDING_NEW_BACKENDS.md` - comprehensive guide for implementing new platform backends

- `tests/test_platforms.py` - 18 new tests for platform registry and implementations

## [0.1.0]

### Added

- Python package with CLI (`gen-dsp`) for automated project generation

- `gen-dsp init` command to create projects from gen~ exports

- `gen-dsp build` command to compile externals

- `gen-dsp detect` command to analyze gen~ exports (buffers, I/O, parameters)

- `gen-dsp patch` command to apply platform-specific fixes

- Automatic buffer detection from gen~ export code

- Automatic exp2f -> exp2 patch for macOS compatibility

- JSON output option for `detect` command

- Dry-run mode for `init` and `patch` commands

- Comprehensive test suite

- **Max/MSP platform support** with CMake build system

  - Generates Max externals (.mxo on macOS, .mxe64 on Windows)

  - Uses max-sdk-base submodule for SDK integration (auto-cloned by `build` command)

  - Native 64-bit signal processing (matches Max's double precision)

  - Thread-safe buffer access via t_buffer_ref lock/unlock API

  - Isolated compilation units to avoid type conflicts between Max SDK and genlib

### Changed

- Converted from manual template-based workflow to Python package

- Templates now bundled inside the package

- Examples moved to test fixtures

### Removed

- Manual `template/` directory (now bundled in package)

- Manual `example/` directory (moved to `tests/fixtures/`)

## [0.0.9]

### Added

- Initial release as template-based workflow

- Support for PureData external generation

- Buffer support (up to 5 single-channel buffers)

- Custom sample rate and block size messages (`pdsr`, `pdbs`)

- Buffer remapping via `pdset` message

- Examples: gigaverb, RamplePlayer, spectraldelayfb

### Notes

- Tested with Max 8.3.2 and Max 9

- Targets Organelle synth but works on macOS and Linux
