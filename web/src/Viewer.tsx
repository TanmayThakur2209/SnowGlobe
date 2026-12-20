/// <reference types="vite/client" />
import { useEffect, useRef, useState } from "react";
import * as T from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { SparkRenderer, SplatMesh } from "@sparkjsdev/spark";
import { api, requestHeaders, mid, role, url, type Input, type Summary } from "./api";
type Frame = {
  image: string;
  source: string;
  time: number | null;
  width: number;
  height: number;
  intrinsics: { fy: number };
  cameraToWorld: number[];
};
type Heat = Summary & {
  scale: number;
  cells: { xyz: number[]; good: boolean }[];
  previous?: Summary;
  advice?: { position: number[]; target: number[]; text: string };
};
type Path = { frames: Frame[]; items: Input[]; coverage?: Heat };
const loadMadrid = Object.values(
  import.meta.glob<{ frames: Frame[] }>("../../madrid-cameras.json"),
).at(0);
const pose = (f: Frame) => {
  const p = new T.Vector3(),
    q = new T.Quaternion();
  new T.Matrix4().fromArray(f.cameraToWorld).decompose(p, q, new T.Vector3());
  return { ...f, p, q };
};
const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
async function get(path: string, external = false): Promise<Blob> {
  const r = await fetch(path, { headers: external ? {} : await requestHeaders() });
  if (!r.ok)
    throw Error("Unable to open media. Check the link and its expiry.");
  if (
    !external &&
    r.headers.get("content-type")?.includes("application/json")
  ) {
    const signed = await r.json();
    return get(signed.url, true);
  }
  return r.blob();
}
function world(canvas: HTMLCanvasElement, fail: (s: string) => void) {
  const gl = canvas.getContext("webgl2");
  if (!gl)
    throw Error("WebGL 2 required. Enable hardware acceleration and reload.");
  const renderer = new T.WebGLRenderer({ canvas, context: gl });
  renderer.setClearColor(0x060f1a);
  const scene = new T.Scene(),
    camera = new T.PerspectiveCamera(48, 1, 0.01, 5000),
    spark = new SparkRenderer({ renderer });
  scene.add(spark);
  const orbit = new OrbitControls(camera, canvas);
  orbit.enabled = false;
  let home: T.Sphere | undefined;
  let mesh: SplatMesh | undefined,
    track: ReturnType<typeof pose>[] = [],
    scale = 1,
    transition = 0,
    ratio = Math.min(devicePixelRatio, 1.5),
    slow = 0,
    last = 0,
    dead = false,
    snap = false;
  const overlay = new T.Group();
  scene.add(overlay);
  function size() {
    renderer.setPixelRatio(ratio);
    renderer.setSize(innerWidth, innerHeight, false);
    camera.aspect = innerWidth / innerHeight;
    camera.updateProjectionMatrix();
  }
  size();
  window.addEventListener("resize", size);
  canvas.addEventListener("webglcontextlost", () =>
    fail("Graphics memory unavailable. Reload and try Preview quality."),
  );
  const keys = new Set<string>();
  function down(e: KeyboardEvent) {
    keys.add(e.key.toLowerCase());
  }
  function up(e: KeyboardEvent) {
    keys.delete(e.key.toLowerCase());
  }
  window.addEventListener("keydown", down);
  window.addEventListener("keyup", up);
  function move(t: number) {
    if (!track.length || orbit.enabled) return;
    let j = track.findIndex((f) => Number(f.time) >= t);
    if (j < 0) j = track.length - 1;
    const a = track[Math.max(0, j - 1)],
      b = track[j],
      u = T.MathUtils.clamp(
        (t - Number(a.time)) / (Number(b.time) - Number(a.time) || 1),
        0,
        1,
      );
    const k = performance.now() < transition ? 0.18 : 1;
    camera.position.lerp(a.p.clone().lerp(b.p, u), k);
    camera.quaternion.slerp(a.q.clone().slerp(b.q, u), k);
    camera.fov = T.MathUtils.radToDeg(
      2 *
        Math.atan(
          (a.height / (2 * a.intrinsics.fy)) *
            Math.min(1, a.width / a.height / camera.aspect),
        ),
    );
    camera.updateProjectionMatrix();
  }
  let time = 0;
  renderer.setAnimationLoop((now) => {
    if (!mesh) return;
    if (now - last > 44 && ++slow > 30 && ratio > 0.7) {
      ratio *= 0.8;
      size();
      slow = 0;
    }
    const dt = Math.min(0.08, (now - last) / 1000);
    last = now;
    if (orbit.enabled) {
      const v = new T.Vector3(
        +keys.has("d") - +keys.has("a"),
        +keys.has("e") - +keys.has("q"),
        +keys.has("s") - +keys.has("w"),
      )
        .applyQuaternion(camera.quaternion)
        .multiplyScalar(scale * dt);
      camera.position.add(v);
      orbit.target.add(v);
      orbit.update();
    } else move(time);
    renderer.render(scene, camera);
    if (snap) {
      snap = false;
      canvas.toBlob((blob) => {
        if (blob) {
          const a = document.createElement("a");
          a.href = URL.createObjectURL(blob);
          a.download = "SnowGlobe.png";
          a.click();
          setTimeout(() => URL.revokeObjectURL(a.href), 5000);
        }
      });
    }
  });
  function clear() {
    for (const o of [...overlay.children]) {
      if (o instanceof T.Mesh || o instanceof T.Points || o instanceof T.Line) {
        o.geometry.dispose();
        o.material.dispose();
        if (o instanceof T.InstancedMesh) o.dispose();
      }
      overlay.remove(o);
    }
  }
  function explore(on: boolean) {
    if (on && !orbit.enabled) {
      camera.up.set(0, 1, 0).applyQuaternion(camera.quaternion);
      orbit.target
        .copy(camera.position)
        .addScaledVector(camera.getWorldDirection(new T.Vector3()), scale);
      orbit.enabled = true;
      orbit.update();
    } else if (!on) orbit.enabled = false;
  }
  return {
    async load(file: Blob, path: Path) {
      const bytes = await file.arrayBuffer();
      const h = new TextDecoder()
        .decode(bytes.slice(0, 65536))
        .split("end_header")[0];
      if (
        !h.startsWith("ply") ||
        !["scale_0", "rot_0", "opacity", "f_dc_0"].every((s) => h.includes(s))
      )
        throw Error(
          "Choose a trained Gaussian PLY. Sparse points cannot be rendered here.",
        );
      if (dead) return;
      const next = new SplatMesh({
        fileBytes: bytes,
        fileName: "scene.ply",
        raycastable: false,
      });
      try {
        await next.initialized;
        if (!next.numSplats) throw Error("Empty scene");
      } catch (e) {
        next.dispose();
        throw e;
      }
      if (dead) {
        next.dispose();
        return 0;
      }
      if (mesh) {
        scene.remove(mesh);
        mesh.dispose();
      }
      mesh = next;
      scene.add(mesh);
      clear();
      track = [];
      explore(false);
      scale = path.coverage?.scale || 1;
      if (!path.frames.length) {
        const sphere = mesh.getBoundingBox().getBoundingSphere(new T.Sphere());
        home = sphere;
        scale = Math.max(0.1, sphere.radius);
        camera.up.set(0, 1, 0);
        camera.position
          .copy(sphere.center)
          .add(new T.Vector3(0, 0, scale * 2.6));
        camera.lookAt(sphere.center);
        explore(true);
        orbit.target.copy(sphere.center);
      }
      return mesh.numSplats;
    },
    select(frames: Frame[], t: number) {
      track = frames.map(pose);
      time = t;
      transition = reduced ? 0 : performance.now() + 420;
      explore(false);
      move(time);
    },
    resetLocal() {
      if (home) {
        camera.position.copy(home.center).add(new T.Vector3(0, 0, scale * 2.6));
        orbit.target.copy(home.center);
        orbit.update();
      }
    },
    seek(t: number) {
      time = t;
    },
    explore,
    screenshot() {
      snap = true;
    },
    heat(path: Path, on: boolean) {
      clear();
      if (!on || !path.coverage) return;
      const c = path.coverage,
        colors: number[] = [];
      const geo = new T.BufferGeometry().setFromPoints(
        c.cells.map((v) => {
          colors.push(...new T.Color(v.good ? 0x50ffd3 : 0xff9641).toArray());
          return new T.Vector3().fromArray(v.xyz);
        }),
      );
      geo.setAttribute("color", new T.Float32BufferAttribute(colors, 3));
      overlay.add(
        new T.Points(
          geo,
          new T.PointsMaterial({
            size: 6,
            sizeAttenuation: false,
            vertexColors: true,
            depthTest: false,
            transparent: true,
            opacity: 0.86,
          }),
        ),
      );
      // Fit the observed region independently of the last lens and distant outliers.
      const positions = path.frames.map((f) => pose(f).p);
      const points = c.cells.map((v) => new T.Vector3().fromArray(v.xyz));
      const bounds = new T.Box3().setFromPoints(positions);
      if (points.length) {
        const core = new T.Box3();
        for (const axis of ["x", "y", "z"] as const) {
          const values = points.map((p) => p[axis]).sort((a, b) => a - b);
          const trim = Math.floor(values.length * 0.05);
          core.min[axis] = values[trim];
          core.max[axis] = values[values.length - trim - 1];
        }
        bounds.union(core);
      }
      const radius = Math.max(
        scale,
        bounds.getSize(new T.Vector3()).length() / 2,
      );
      const markerScale = Math.max(scale, radius * 0.45);
      const markers = new T.InstancedMesh(
        new T.ConeGeometry(0.024 * markerScale, 0.07 * markerScale, 5).rotateX(
          -Math.PI / 2,
        ),
        new T.MeshBasicMaterial({ depthTest: false, transparent: true }),
        path.frames.length,
      );
      path.frames.forEach((f, i) => {
        markers.setMatrixAt(i, new T.Matrix4().fromArray(f.cameraToWorld));
        markers.setColorAt(
          i,
          new T.Color().setHSL(
            (path.items.findIndex((s) => s.id === f.source) * 0.32 + 0.56) % 1,
            0.85,
            0.68,
          ),
        );
      });
      overlay.add(markers);
      if (c.advice) {
        const a = c.advice;
        overlay.add(
          new T.Line(
            new T.BufferGeometry().setFromPoints(
              [a.position, a.target].map((v) => new T.Vector3().fromArray(v)),
            ),
            new T.LineBasicMaterial({
              color: 0xffc04a,
              depthTest: false,
              transparent: true,
            }),
          ),
        );
      }
      explore(true);
      const center = bounds.getCenter(new T.Vector3());
      camera.fov = 48;
      camera.updateProjectionMatrix();
      const halfAngle = Math.atan(
        Math.tan(T.MathUtils.degToRad(24)) * Math.min(1, camera.aspect),
      );
      orbit.target.copy(center);
      camera.position
        .copy(center)
        .add(
          new T.Vector3(1, 1.4, 1).setLength(
            (radius * 1.1) / Math.sin(halfAngle),
          ),
        );
      orbit.update();
    },
    dispose() {
      dead = true;
      renderer.setAnimationLoop(null);
      window.removeEventListener("resize", size);
      window.removeEventListener("keydown", down);
      window.removeEventListener("keyup", up);
      clear();
      orbit.dispose();
      mesh?.dispose();
      spark.dispose();
      renderer.dispose();
    },
  };
}
function Original({
  item,
  t,
  play,
}: {
  item: Input;
  t: number;
  play: boolean;
}) {
  const ref = useRef<HTMLVideoElement>(null),
    [src, set] = useState(""),
    [error, fail] = useState("");
  const local = t - (item.offset_seconds ?? 0);
  useEffect(() => {
    let alive = true,
      object = "";
    const path = url(mid, "/source/" + item.id);
    set("");
    fail("");
    if (!role) set(path);
    else
      get(path)
        .then((b) => {
          if (alive) set((object = URL.createObjectURL(b)));
        })
        .catch((e) => fail(e.message));
    return () => {
      alive = false;
      if (object) URL.revokeObjectURL(object);
    };
  }, [item]);
  const unavailable =
    item.kind === "video" &&
    (item.offset_seconds == null || local < 0 || local >= (item.duration || 0));
  useEffect(() => {
    const v = ref.current;
    if (!v || !src || unavailable) return;
    if (Math.abs(v.currentTime - local) > (play ? 0.22 : 0.025))
      v.currentTime = local;
    if (play && v.paused) void v.play().catch(() => {});
    if (!play) v.pause();
  }, [t, src, play, local, unavailable]);
  return (
    <div className="original">
      {unavailable
        ? "Recording unavailable here. Check time or sync offset."
        : error ||
          (!src ? (
            "Opening original…"
          ) : item.kind === "photo" ? (
            <img
              src={src}
              onError={() =>
                fail("Original format unavailable in this browser")
              }
            />
          ) : (
            <video
              muted
              playsInline
              ref={ref}
              src={src}
              onError={() => fail("Original codec unavailable in this browser")}
            />
          ))}
    </div>
  );
}
export default function Viewer() {
  const canvas = useRef<HTMLCanvasElement>(null),
    engine = useRef<ReturnType<typeof world> | null>(null);
  const [tour, touring] = useState(false);
  const [path, setPath] = useState<Path>({ frames: [], items: [] }),
    [source, setSource] = useState(""),
    [t, seek] = useState(0),
    [play, toggle] = useState(false),
    [free, unlock] = useState(false),
    [heat, show] = useState(false),
    [original, compare] = useState(false),
    [msg, set] = useState(mid ? "Opening memory…" : ""),
    [count, loaded] = useState(0),
    [madrid, useMadrid] = useState(false),
    [title, name] = useState("Local scene"),
    [credit, credits] = useState(false);
  const item = path.items.find((i) => i.id === source),
    c = path.coverage;
  const times = path.frames
      .filter((f) => f.time != null)
      .map((f) => Number(f.time)),
    lo = times.length ? Math.min(...times) : 0,
    hi = times.length ? Math.max(...times) : 0;
  const photos = times.length === 0 && path.frames.length > 1;
  const frames = path.frames.filter((f) => f.source === source);
  const outside =
    frames.length === 0 ||
    (item?.kind === "video" &&
      (frames[0]?.time == null ||
        t < Number(frames[0].time) - 0.34 ||
        t > Number(frames.at(-1)?.time) + 0.34));
  function select(p: Path, id: string, time: number) {
    touring(false);
    const views = p.frames.filter((f) => f.source === id);
    setSource(id);
    show(false);
    engine.current?.heat(p, false);
    if (views.length) {
      unlock(false);
      engine.current?.select(views, time);
    } else {
      unlock(true);
      engine.current?.explore(true);
      compare(true);
    }
  }
  async function open(blob: Blob, p: Path, label: string) {
    set("Decoding Gaussians…");
    toggle(false);
    try {
      const n = await engine.current?.load(blob, p);
      if (!n) return;
      loaded(n);
      setPath(p);
      name(label);
      set("");
      compare(false);
      show(false);
      const first = p.frames.find((f) => f.time != null) || p.frames[0];
      const time = first?.time ?? 0;
      seek(time);
      if (first) select(p, first.source, time);
      else {
        unlock(true);
        setSource("");
      }
    } catch (e) {
      set(String(e));
    }
  }
  async function manual(f?: File) {
    if (!f || msg.startsWith("Decoding")) return;
    const frames =
      madrid && loadMadrid
        ? (await loadMadrid()).frames.map((v, i) => ({
            ...v,
            time: i / 3,
            source: "madrid",
          }))
        : [];
    credits(madrid);
    await open(
      f,
      {
        frames,
        items: madrid
          ? [
              {
                id: "madrid",
                name: "Madrid",
                kind: "video",
                author: "POPtravel",
              },
            ]
          : [],
      },
      f.name,
    );
  }
  useEffect(() => {
    try {
      engine.current = world(canvas.current!, set);
    } catch (e) {
      set(String(e));
      return;
    }
    let active = true;
    if (mid)
      void (async () => {
        const [p, d, meta] = await Promise.all([
          api<Path | { url: string }>(url(mid, "/cameras")).then(
            async (value) => {
              if (!("url" in value)) return value;
              const response = await fetch(value.url);
              if (!response.ok)
                throw Error(
                  "Unable to load camera path. Reopen the invitation.",
                );
              return (await response.json()) as Path;
            },
          ),
          api<{ url?: string }>(url(mid, "/download")),
          api<{ name: string; credits?: string }>(url(mid, "/invite")),
        ]);
        const blob = d.url
          ? await get(d.url, true).catch(() => get(url(mid, "/scene")))
          : await get(url(mid, "/scene"));
        if (active) {
          credits(!!meta.credits);
          await open(blob, p, meta.name);
        }
      })().catch((e) => set(String(e)));
    return () => {
      active = false;
      engine.current?.dispose();
    };
  }, []);
  useEffect(() => {
    engine.current?.seek(t);
  }, [t]);
  useEffect(() => {
    if (!play) return;
    const start = performance.now(),
      from = t >= hi ? lo : t;
    const timer = setInterval(() => {
      const v = from + (performance.now() - start) / 1000;
      seek(Math.min(v, hi));
      if (v >= hi) toggle(false);
    }, 33);
    return () => clearInterval(timer);
  }, [play]);
  useEffect(() => {
    if (!tour) return;
    const left = path.frames.map(pose);
    let current = left.splice(
      Math.max(
        0,
        left.findIndex((f) => f.source === source),
      ),
      1,
    )[0];
    const order = [current];
    while (left.length) {
      left.sort(
        (a, b) => a.p.distanceTo(current.p) - b.p.distanceTo(current.p),
      );
      current = left.shift()!;
      order.push(current);
    }
    const route = order.map((f, i) => ({ ...f, time: i * 2 }));
    unlock(false);
    compare(false);
    show(false);
    engine.current?.heat(path, false);
    engine.current?.select(route, 0);
    const begin = performance.now(),
      timer = setInterval(() => {
        const elapsed = (performance.now() - begin) / 1000;
        engine.current?.seek(elapsed);
        setSource(
          route[Math.min(route.length - 1, Math.round(elapsed / 2))].source,
        );
        if (elapsed >= route.length * 2 - 2) touring(false);
      }, 40);
    return () => clearInterval(timer);
  }, [tour]);
  function reset() {
    if (!path.frames.length) engine.current?.resetLocal();
    touring(false);
    toggle(false);
    if (frames.length) {
      const time = frames[0].time ?? t;
      seek(time);
      select(path, source, time);
    }
  }
  function explore() {
    touring(false);
    toggle(false);
    if (free && frames.length) select(path, source, t);
    else {
      unlock(true);
      engine.current?.explore(true);
    }
  }
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if ((e.target as Element).matches("input,button,select")) return;
      if (e.key === " " && hi > lo) {
        e.preventDefault();
        toggle(!play);
      }
      if (e.key === "r") reset();
      if (e.key === "f") explore();
      if (e.key === "ArrowRight" || e.key === "ArrowLeft")
        seek(
          Math.max(lo, Math.min(hi, t + (e.key === "ArrowRight" ? 1 : -1) / 3)),
        );
    }
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  });
  return (
    <main
      className="viewer"
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        e.preventDefault();
        if (!mid && !msg.startsWith("Decoding"))
          void manual(e.dataTransfer.files[0]);
      }}
    >
      <canvas ref={canvas} aria-label="Gaussian memory" />
      <header>
        {role ? <b>SnowGlobe</b> : <a href="/?library">← Memories</a>}
        <strong>{title}</strong>
        {!role && mid && <a href={"/?edit=" + mid}>Share & add</a>}
        {!mid && (
          <label>
            Open PLY
            <input
              hidden
              type="file"
              accept=".ply"
              onChange={(e) => void manual(e.target.files?.[0])}
            />
          </label>
        )}
      </header>
      {(!count || msg) && (
        <div className="notice">
          <h2>{msg || "Open a Gaussian scene"}</h2>
          {mid ? (
            msg.startsWith("Opening") || msg.startsWith("Decoding") ? null : (
              <button onClick={() => location.reload()}>Reload</button>
            )
          ) : (
            <>
              {loadMadrid && (
                <label>
                  <input
                    type="checkbox"
                    checked={madrid}
                    onChange={(e) => useMadrid(e.target.checked)}
                  />{" "}
                  Use supplied Madrid camera path
                </label>
              )}
              <label className="gold">
                Choose or drop a trained PLY
                <input
                  hidden
                  type="file"
                  accept=".ply"
                  onChange={(e) => void manual(e.target.files?.[0])}
                />
              </label>
            </>
          )}
        </div>
      )}
      {original && item && (
        <Original key={source} item={item} t={t} play={play} />
      )}
      {heat && c && (
        <aside>
          <details open={!window.matchMedia("(max-width: 640px)").matches}>
            <summary>Observed geometry</summary>
            <p>
              Mint · strong {c.strong} / {c.observed} occupied cells. Amber ·
              weaker evidence. Cones · registered views. Empty space is unknown.
            </p>
            <p>{c.advice?.text}</p>
            <p>
              {c.previous &&
                "Previous model: " +
                  c.previous.points +
                  " points, " +
                  c.previous.registered +
                  " views → "}
              {c.points} points, {c.registered} views
            </p>
            {path.items.map((i) => (
              <p key={i.id}>
                {i.name} · {i.registered}/{i.selected} views · {i.landmarks}{" "}
                landmarks · {i.exclusive} exclusive. {i.issue}
              </p>
            ))}
            {!role && <a href={"/?edit=" + mid}>Add another angle →</a>}
          </details>
        </aside>
      )}
      {!!count && (
        <section className="dock">
          {outside && item && !heat && (
            <p>
              No matching 3D pose here. Showing the closest available static
              view.
            </p>
          )}
          <div>
            {path.items.length > 0 && (
              <select
                aria-label="Perspective"
                value={source}
                onChange={(e) => select(path, e.target.value, t)}
              >
                {path.items.map((i) => (
                  <option key={i.id} value={i.id}>
                    {i.name}
                  </option>
                ))}
              </select>
            )}
            {photos && (
              <button aria-pressed={tour} onClick={() => touring(!tour)}>
                Photo tour
              </button>
            )}
            {mid && (
              <button
                aria-pressed={original}
                onClick={() => compare(!original)}
              >
                Original
              </button>
            )}
            <button onClick={explore}>
              {free && frames.length > 0 ? "Return to path" : "Orbit / WASD"}
            </button>
            {c && (
              <button
                aria-pressed={heat}
                onClick={() => {
                  touring(false);
                  toggle(false);
                  if (!heat) compare(false);
                  show(!heat);
                  engine.current?.heat(path, !heat);
                  unlock(!heat);
                  if (heat) select(path, source, t);
                }}
              >
                Coverage
              </button>
            )}
            <button onClick={reset}>Reset</button>
            <button onClick={() => engine.current?.screenshot()}>
              Snapshot
            </button>
          </div>
          {hi > lo && (
            <div>
              <button
                onClick={() => {
                  if (free && frames.length) select(path, source, t);
                  toggle(!play);
                }}
              >
                {play ? "Pause" : "Play"}
              </button>
              <input
                type="range"
                aria-label="Event time"
                min={lo}
                max={hi}
                step=".01"
                value={t}
                onChange={(e) => seek(+e.target.value)}
              />
              {t.toFixed(2)}s
            </div>
          )}
          <small>
            {count.toLocaleString()} Gaussians · Static 3D{" "}
            {free ? "· Drag to orbit, pinch to zoom" : ""}{" "}
            {credit && (
              <>
                {" "}
                ·{" "}
                <a href="https://commons.wikimedia.org/wiki/File:Walking_in_MADRID_-_Spain_-_Christmas_Lights_-_4K_60fps_(UHD).webm">
                  POPtravel
                </a>{" "}
                ·{" "}
                <a href="https://creativecommons.org/licenses/by/3.0/">
                  CC BY 3.0
                </a>{" "}
                · resized & reconstructed
              </>
            )}
          </small>
        </section>
      )}
    </main>
  );
}
