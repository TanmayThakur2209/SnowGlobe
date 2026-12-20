import { useEffect, useRef, useState, type ReactNode } from "react";
import { watch, type Memory } from "./api";
export default function Home({ nav, demo, cloud = false }: { nav: ReactNode; demo?: Memory; cloud?: boolean }) {
  const ref = useRef<HTMLCanvasElement>(null),
    [enter, go] = useState(false);
  useEffect(() => {
    let stop: (() => void) | undefined,
      alive = true;
    import("./globe")
      .then(({ mount }) => {
        if (alive) stop = mount(ref.current!, demo?.id);
      })
      .catch(() => ref.current?.classList.add("fallback"));
    return () => {
      alive = false;
      stop?.();
    };
  }, [demo?.id]);
  return (
    <main className={"home " + (enter ? "enter" : "")}>
      {nav}
      <section className="hero">
        <div className="copy">
          <div className="label">AN INTERACTIVE PHOTO ALBUM</div>
          <h1>SnowGlobe</h1>
          <h2>
            Don't just watch your memories.
            <br />
            <em>Step inside them.</em>
          </h2>
          <div className="actions">
            <a className="gold" href="/?create">
              Create a Memory <span>↗</span>
            </a>
            {demo ? (
              <button
                onClick={() => {
                  go(true);
                  setTimeout(
                    () => location.assign(watch(demo.id)),
                    matchMedia("(prefers-reduced-motion: reduce)").matches
                      ? 0
                      : 750,
                  );
                }}
              >
                ▷　Explore Demo
              </button>
            ) : (
              <a className="pill" href="/viewer">
                Open a scene
              </a>
            )}
          </div>
        </div>
        <figure>
          <canvas ref={ref} aria-label="Drag to turn the glass snow globe" />
          <figcaption>
            {demo
              ? "MADRID   /   RECONSTRUCTED LANDMARKS"
              : "WINTER   /   DECORATIVE STUDY"}
            　·　DRAG TO TURN
          </figcaption>
        </figure>
      </section>
      <footer>
        From your photos & videos · {cloud ? "Privately stored on AWS" : "Built on this device"}{" "}
        {demo && (
          <span>
            <a href="https://commons.wikimedia.org/wiki/File:Walking_in_MADRID_-_Spain_-_Christmas_Lights_-_4K_60fps_(UHD).webm">
              POPtravel
            </a>
            　·　
            <a href="https://creativecommons.org/licenses/by/3.0/">CC BY 3.0</a>
            　·　3D adaptation
          </span>
        )}
      </footer>
    </main>
  );
}
