import { useEffect, useState, lazy, Suspense } from "react";
import { logout } from "./auth";
import {
  api,
  url,
  watch,
  params,
  mid,
  role,
  headers,
  type Memory,
} from "./api";
const Home = lazy(() => import("./Home"));
const hosted = !!document.querySelector('meta[name="guest-only"],meta[name="cloud-app"]');
type Info = {
  stage: string;
  status: string;
  name: string;
  cloud: boolean;
  guest: string;
};
type Ticket = {
  url: string;
  fields?: Record<string, string>;
  key: string;
  method?: "PUT";
};
const types =
  ".jpg,.jpeg,.png,.webp,.heic,.heif,.mp4,.mov,.m4v,.mkv,.avi,.webm,.mts,.3gp";
const err = (e: unknown) => (e instanceof Error ? e.message : String(e));
const active = (m?: Memory) =>
  !!m && ["processing", "queued"].includes(m.status);
function Upload({
  id,
  cloud,
  refresh,
}: {
  id: string;
  cloud: boolean;
  refresh: () => void;
}) {
  const [author, set] = useState(role ? "" : "Organizer"),
    [status, report] = useState(""),
    [busy, lock] = useState(false);
  async function send(files: FileList) {
    const batch = Array.from(files);
    if (!batch.length || busy) return;
    if (!author.trim()) {
      report("Enter a contributor name first.");
      return;
    }
    lock(true);
    try {
      for (const f of batch) {
        if (hosted && f.size > 256 * 1024 ** 2)
          throw Error("Choose a shorter clip or a file up to 256 MiB.");
        if (
          !types.split(",").some((x) => f.name.toLowerCase().endsWith(x)) ||
          !f.size
        )
          throw Error("Unsupported or empty file: " + f.name);
        report("Preparing " + f.name);
        const form = new FormData();
        const ticket = cloud
          ? await api<Ticket>(url(id, "/ticket"), {
              name: f.name,
              size: f.size,
              author,
            })
          : null;
        if (ticket?.fields) {
          for (const [k, v] of Object.entries(ticket.fields)) form.append(k, v);
          form.append("file", f);
        } else {
          form.append("author", author);
          form.append("files", f);
        }
        await new Promise<void>((ok, no) => {
          const xhr = new XMLHttpRequest();
          xhr.open(ticket?.method ?? "POST", ticket?.url || url(id, "/videos"));
          if (ticket?.method === "PUT")
            xhr.setRequestHeader("If-None-Match", "*");
          if (!ticket)
            for (const [k, v] of Object.entries(headers))
              xhr.setRequestHeader(k, v);
          let last = 0;
          xhr.upload.onprogress = (e) => {
            if (e.lengthComputable) {
              const percent = Math.floor((e.loaded / e.total) * 100);
              report(f.name + " · " + percent + "% transferred");
              if (role && percent < 100 && Date.now() - last > 1000) {
                last = Date.now();
                void api(url(id, "/transfer"), { author, percent }).catch(
                  () => {},
                );
              }
            }
          };
          xhr.onerror = () =>
            no(Error("Transfer interrupted. Check the connection."));
          xhr.onload = () =>
            xhr.status >= 200 && xhr.status < 300
              ? ok()
              : no(
                  Error(
                    "Upload rejected. Check the link, format and file size.",
                  ),
                );
          xhr.send(ticket?.method === "PUT" ? f : form);
        });
        if (ticket) await api(url(id, "/finish/" + ticket.key), {});
        refresh();
      }
      report(
        role && cloud
          ? "Uploaded. Waiting for local validation."
          : "Received " + batch.length + " file(s). Thank you.",
      );
    } catch (e) {
      report(err(e));
    } finally {
      if (role)
        void api(url(id, "/transfer"), { author, percent: null }).catch(
          () => {},
        );
      lock(false);
    }
  }
  return (
    <section className="stack">
      <label>
        Contributor name
        <input
          value={author}
          maxLength={60}
          onChange={(e) => set(e.target.value)}
        />
      </label>
      <label
        className="drop"
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault();
          void send(e.dataTransfer.files);
        }}
      >
        <input
          type="file"
          multiple
          hidden
          accept={types}
          disabled={busy}
          onChange={(e) => {
            if (e.target.files) void send(e.target.files);
            e.target.value = "";
          }}
        />
        <strong>
          {busy ? "Receiving media…" : "Drop photos or videos, or browse"}
        </strong>
        <small>
          JPEG, PNG, WebP, HEIC or video ·{" "}
          {cloud ? "Private S3" : "Local storage"} ·{" "}
          {hosted
            ? "256 MiB per file · 1 GiB per invitation"
            : "4 GiB per file"}
        </small>
      </label>
      <p role="status">{status}</p>
    </section>
  );
}
function Share({ m, origin }: { m: Memory; origin: string }) {
  const [link, show] = useState(""),
    [qr, code] = useState(""),
    [hours, expire] = useState(24),
    [issuing, setIssuing] = useState(false),
    [msg, set] = useState("");
  async function issue(kind: string, h = hours) {
    setIssuing(true);
    set(h ? "Preparing private link…" : "Revoking link…");
    show("");
    code("");
    try {
      const data = await api<{ token: string }>(
        url(m.id, "/links/" + kind + "?hours=" + h),
        {},
      );
      show("");
      code("");
      set(h ? "" : "Link revoked.");
      if (h) {
        const l =
          origin + "/?memory=" + m.id + "&role=" + kind + "#" + data.token;
        show(l);
        code(
          await (
            await import("qrcode")
          ).toDataURL(l, { margin: 2, width: 192 }),
        );
      }
    } catch (e) {
      set(err(e));
    } finally {
      setIssuing(false);
    }
  }
  return (
    <details>
      <summary>Invite contributors & share privately</summary>
      <div className="stack">
        <small>
          New links replace earlier links of the same kind. Viewers can access
          originals and names.{" "}
          {origin.includes("127.0.0.1")
            ? "This address works on this computer only. Configure the guest address for phones."
            : ""}
        </small>
        <label>
          Expires in{" "}
          <select value={hours} onChange={(e) => expire(+e.target.value)}>
            {[1, 24, 72, 168].map((h) => (
              <option key={h} value={h}>
                {h} hours
              </option>
            ))}
          </select>
        </label>
        {["add", "view"].map((k) => (
          <div className="flex gap-3" key={k}>
            <button
              disabled={issuing || (k === "view" && !m.metrics.registered)}
              onClick={() => issue(k)}
            >
              {k === "add" ? "Contribution link" : "Viewing link"}
            </button>
            <button disabled={issuing} onClick={() => issue(k, 0)}>
              Revoke {k}
            </button>
          </div>
        ))}
        {link && (
          <>
            <img src={qr} alt="Private QR code" />
            <input readOnly value={link} onFocus={(e) => e.target.select()} />
            <button
              onClick={() =>
                navigator.clipboard.writeText(link).then(
                  () => set("Copied"),
                  () => set("Select and copy the link above"),
                )
              }
            >
              Copy link
            </button>
          </>
        )}
        {msg}
      </div>
    </details>
  );
}
const stages = [
  ["upload", "Upload"],
  ["video_validation", "Media validation & sync"],
  ["frame_extraction", "Frame selection"],
  ["feature_matching", "Feature matching"],
  ["camera_reconstruction", "Camera reconstruction"],
  ["gaussian_training", "Gaussian training"],
  ["scene_export", "Scene export"],
  ["ready", "Ready"],
];
function duration(seconds: number) {
  const n = Math.max(0, Math.floor(seconds));
  return (
    (n >= 3600 ? Math.floor(n / 3600) + "h " : "") +
    (n >= 60 ? (Math.floor(n / 60) % 60) + "m " : "") +
    (n % 60) +
    "s"
  );
}
function Stage({ m }: { m: Memory }) {
  const a = m.activity;
  const running = m.status === "processing";
  const index = stages.findIndex(([key]) => key === m.stage);
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (!running) return;
    const tick = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(tick);
  }, [running]);
  const elapsed = (start: string) => duration((now - Date.parse(start)) / 1000);
  const selected = m.items.reduce((sum, item) => sum + (item.selected ?? 0), 0);
  const registered = m.items.reduce(
    (sum, item) => sum + (item.registered ?? 0),
    0,
  );
  return (
    <div className="stage">
      <div className="orb" aria-hidden="true" />
      <div className="job-detail">
        {running && (
          <small>
            Stage {index + 1} of {stages.length} · {index} completed
          </small>
        )}
        <h3>{running ? stages[index]?.[1] : m.status}</h3>
        <p role="status">{m.message}</p>
        {running && (
          <>
            <div className="job-count">
              <span>
                {a?.done != null ? (
                  <>
                    {a.done.toLocaleString()} / {a.total?.toLocaleString()}{" "}
                    {a.unit}
                  </>
                ) : a?.total ? (
                  <>
                    {a.total.toLocaleString()} {a.unit} planned
                  </>
                ) : a?.poses != null ? (
                  <>{a.poses} poses registered</>
                ) : null}
              </span>
              {m.progress != null && (
                <strong>{Math.floor(m.progress * 100)}%</strong>
              )}
            </div>
            <progress
              aria-label={a?.unit ?? m.message}
              max={1}
              value={m.progress ?? undefined}
            />
            <div className="job-meta">
              {a?.started && <span>Elapsed {elapsed(a.started)}</span>}
              {a?.since && <span>This stage {elapsed(a.since)}</span>}
              {index >= 3 && selected > 0 && (
                <span>{selected} selected views</span>
              )}
              {index >= 5 && <span>{registered} registered</span>}
              {a?.rate && <span>{a.rate} steps/s</span>}
            </div>
            {index === 5 && (
              <p>
                {a?.eta_seconds
                  ? "About " +
                    duration(a.eta_seconds) +
                    " left in training · export follows"
                  : m.progress === 1
                    ? "Finishing training"
                    : "Training ETA pending fresh step readings"}
              </p>
            )}
            <details className="job-steps">
              <summary>Up next · {stages[index + 1]?.[1]}</summary>
              {stages.map(([key, name], i) => (
                <div key={key} aria-current={i === index ? "step" : undefined}>
                  {i < index ? "✓" : i === index ? "→" : "○"} {name}
                </div>
              ))}
            </details>
          </>
        )}
        {m.error && <p className="warn">{m.error}</p>}
      </div>
    </div>
  );
}
export default function Portal() {
  const edit = params.get("edit"),
    [info, config] = useState<Info>(),
    [list, update] = useState<Memory[]>([]),
    [error, fail] = useState(""),
    [pending, wait] = useState(false);
  const m = list.find((x) => x.id === edit);
  const [quality, q] = useState(""),
    [start, s] = useState(""),
    [length, l] = useState(""),
    [offsets, correct] = useState<Record<string, number | null>>({});
  const [auto, follow] = useState(false);
  async function reload() {
    if (!role) update(await api<Memory[]>("/api/memories"));
  }
  async function act(fn: () => Promise<void>) {
    wait(true);
    fail("");
    try {
      await fn();
      await reload();
    } catch (e) {
      fail(err(e));
    } finally {
      wait(false);
    }
  }
  useEffect(() => {
    api<Info>(role ? url(mid, "/invite") : "/api/capabilities")
      .then(config)
      .catch((e) => fail(err(e)));
    const tick = () =>
      reload().catch(() => fail("Cannot reach the local service."));
    void tick();
    if (role) {
      const poll = setInterval(
        () =>
          api<Info>(url(mid, "/invite"))
            .then((result) => {
              config(result);
              fail("");
            })
            .catch((e) => {
              config(undefined);
              fail(err(e));
            }),
        5000,
      );
      return () => clearInterval(poll);
    }
    if (!role && (edit || params.has("library"))) {
      const timer = setInterval(tick, 1900);
      return () => clearInterval(timer);
    }
  }, []);
  useEffect(() => {
    if (auto && m?.status === "completed") location.assign(watch(m.id));
  }, [auto, m?.status]);
  const demo =
    list.find(
      (i) => i.credits && i.metrics.registered && i.items.length === 1,
    ) || list.find((i) => i.credits && i.metrics.registered);
  const nav = (
    <header>
      <a className="brand" href="/">
        ✧ SnowGlobe
      </a>
      {!role && (
        <nav className="flex items-center gap-5">
          <a href="/viewer">Open PLY</a>
          <a href="/?library">My Memories</a>
          {document.querySelector('meta[name="cloud-app"]') && <button onClick={() => void logout()}>Sign out</button>}
        </nav>
      )}
    </header>
  );
  if (!role && !edit && !params.has("library") && !params.has("create"))
    return (
      <Suspense fallback={nav}>
        <Home nav={nav} demo={demo} cloud={hosted} />
      </Suspense>
    );
  return (
    <>
      {nav}
      <main className="page">
        {error && (
          <p className="warn" role="alert">
            {error}
          </p>
        )}
        {role === "add" ? (
          info && (
            <>
              <small>YOU’RE INVITED TO CONTRIBUTE</small>
              <h2>{info.name}</h2>
              <p>
                Share a different angle. Include shared sound when possible. The
                organizer and private viewers can see your files.
              </p>
              <p>
                Event status ·{" "}
                {(info.status === "processing"
                  ? info.stage
                  : info.status
                ).replaceAll("_", " ")}
              </p>
              <Upload id={mid} cloud={info.cloud} refresh={() => {}} />
            </>
          )
        ) : params.has("create") ? (
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault();
              const data = Object.fromEntries(new FormData(e.currentTarget));
              void act(async () => {
                const r = await api("/api/memories", data);
                location.assign("/?edit=" + r.id);
              });
            }}
          >
            <small>01 / THE OCCASION</small>
            <h2>Create a memory</h2>
            <label>
              Event title
              <input
                required
                name="name"
                maxLength={120}
                placeholder="A winter evening"
              />
            </label>
            <label>
              Event date
              <input
                required
                type="date"
                name="event_date"
                defaultValue={new Date().toLocaleDateString("sv-SE")}
              />
            </label>
            <label>
              Description (optional)
              <textarea name="description" maxLength={500} />
            </label>
            <button className="gold" disabled={pending}>
              Continue to uploads →
            </button>
          </form>
        ) : edit ? (
          m && (
            <>
              <small>{m.event_date}</small>
              <h2>{m.name}</h2>
              <p>{m.description}</p>
              {m.metrics.registered > 0 && (
                <a className="gold" href={watch(m.id)}>
                  Open saved scene →
                </a>
              )}
              {info && <Share m={m} origin={info.guest} />}
              <Stage m={m} />
              {hosted && m.items.length === 0 && (
                <p className="notice" role="status">
                  Add at least one video or photo below. Reconstruction settings and the run control appear after your files upload.
                </p>
              )}
              {m.transfers?.map((x, i) => (
                <p key={i}>
                  {x.author} · {x.percent}% transferred
                </p>
              ))}
              {m.metrics.cloud_error && (
                <button
                  onClick={() =>
                    act(async () => {
                      await api(url(m.id, "/republish"), {});
                    })
                  }
                >
                  {m.metrics.cloud_error}
                </button>
              )}
              {active(m) ? (
                <button
                  onClick={() =>
                    act(async () => {
                      await api(url(m.id, "/cancel"), {});
                    })
                  }
                >
                  Cancel job
                </button>
              ) : (
                info && (
                  <Upload
                    id={m.id}
                    cloud={info.cloud}
                    refresh={() => void reload()}
                  />
                )
              )}
              {m.metrics.groups && (
                <small>
                  Candidate models ·{" "}
                  {m.metrics.groups
                    .map(
                      (g) =>
                        Object.values(g).reduce((a, b) => a + b, 0) +
                        " poses from " +
                        Object.keys(g).length +
                        " sources",
                    )
                    .join(" / ")}
                  . Only the largest is trained.
                </small>
              )}
              {m.items.length > 0 && (
                <>
                  <h3>Recordings & photos</h3>
                  <small>
                    Offset in seconds from the first video. Positive means
                    later. Blank uses audio matching. Uncertain recordings
                    contribute spatially only.
                  </small>
                  {m.items.map((i) => (
                    <div className="source" key={i.id}>
                      <div>
                        {i.name} · {i.author}
                        <small>
                          {i.status}{" "}
                          {i.offset_seconds != null && i.offset_seconds + " s"}{" "}
                          {i.confidence != null &&
                            " · sync score " + i.confidence}{" "}
                          {i.registered != null &&
                            " · " +
                              i.registered +
                              "/" +
                              i.selected +
                              " views · " +
                              i.duplicates +
                              " duplicates · " +
                              i.weak +
                              " weak"}{" "}
                          {i.issue}
                        </small>
                      </div>
                      {i.kind === "video" &&
                        i.id !==
                          m.items.find((x) => x.kind === "video")?.id && (
                          <input
                            aria-label={"Offset " + i.name}
                            type="number"
                            step=".01"
                            placeholder="Auto"
                            defaultValue={i.manual ?? ""}
                            onChange={(e) =>
                              correct({
                                ...offsets,
                                [i.id]:
                                  e.target.value === ""
                                    ? null
                                    : +e.target.value,
                              })
                            }
                          />
                        )}
                    </div>
                  ))}
                  {!active(m) && (
                    <>
                      {!hosted && <button
                        disabled={pending}
                        onClick={() =>
                          act(async () => {
                            await api(url(m.id, "/analyze"), {});
                          })
                        }
                      >
                        Check audio sync
                      </button>}
                      <form
                        className="stack"
                        onSubmit={(e) => {
                          e.preventDefault();
                          void act(async () => {
                            const result = await api(url(m.id, "/process"), {
                              quality: quality || m.quality,
                              start_seconds: Number(start || m.start_seconds),
                              duration_seconds: Number(
                                length || m.requested_duration,
                              ),
                              offsets,
                            });
                            update([result]);
                            follow(true);
                          });
                        }}
                      >
                        <div className="grid grid-cols-2 gap-4">
                          <label>
                            Start (seconds)
                            <input
                              type="number"
                              min="0"
                              step=".01"
                              defaultValue={m.start_seconds}
                              onChange={(e) => s(e.target.value)}
                            />
                          </label>
                          <label>
                            Length (seconds)
                            <input
                              type="number"
                              min="1"
                              max="30"
                              step=".1"
                              defaultValue={m.requested_duration}
                              onChange={(e) => l(e.target.value)}
                            />
                          </label>
                        </div>
                        <label>
                          Training quality
                          <select
                            value={quality || m.quality}
                            onChange={(e) => q(e.target.value)}
                          >
                            <option value="preview">Preview · 500 steps</option>
                            <option value="balanced">
                              Balanced · 6,000 steps
                            </option>
                            <option value="high">High · 20,000 steps</option>
                          </select>
                        </label>
                        <button className="gold" disabled={pending}>
                          {m.status === "failed" ? "Retry reconstruction" : "Run reconstruction"}
                        </button>
                      </form>
                    </>
                  )}
                </>
              )}
              {hosted && m.items.length > 0 && (
                <p className="notice" role="status">
                  GPU reconstruction is unavailable while the AWS GPU quota is 0 vCPUs. Your uploads are saved. No job has been submitted.
                </p>
              )}
            </>
          )
        ) : (
          <>
            <h2>My Memories</h2>
            <a className="gold" href="/?create">
              Create a Memory
            </a>
            {!list.length && (
              <p>
                Your first memory starts with a walk or a few overlapping
                photos.
              </p>
            )}
            {list.map((x) => (
              <article key={x.id}>
                {x.metrics.registered > 0 && (
                  <a href={watch(x.id)}>
                    <img
                      loading="lazy"
                      src={url(x.id, "/cover")}
                      alt="Source frame"
                    />
                  </a>
                )}
                <div>
                  <small>
                    {x.event_date || x.created_at.slice(0, 10)} ·{" "}
                    {new Set(x.items.map((i) => i.author)).size} contributor
                    {new Set(x.items.map((i) => i.author)).size === 1
                      ? ""
                      : "s"}{" "}
                    ·{" "}
                    {x.status === "processing"
                      ? x.stage.replaceAll("_", " ") +
                        (x.progress == null
                          ? ""
                          : " " + Math.floor(x.progress * 100) + "%")
                      : x.status}
                  </small>
                  <h3>{x.name}</h3>
                  <div className="flex flex-wrap items-center gap-4">
                    {x.metrics.registered > 0 && (
                      <a href={watch(x.id)}>View →</a>
                    )}
                    <a href={"/?edit=" + x.id}>Manage & share</a>
                    <button
                      onClick={() => {
                        if (
                          confirm(
                            "Delete all files and links for " + x.name + "?",
                          )
                        )
                          void act(async () => {
                            await api(url(x.id), undefined, "DELETE");
                          });
                      }}
                    >
                      Delete
                    </button>
                  </div>
                </div>
              </article>
            ))}
          </>
        )}
      </main>
    </>
  );
}
