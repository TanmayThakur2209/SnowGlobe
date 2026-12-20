import { useEffect, useRef, type ReactNode } from "react";
export default function Home({ nav, cloud = false }: { nav: ReactNode; cloud?: boolean }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    let stop: (() => void) | undefined,
      alive = true;
    import("./globe")
      .then(({ mount }) => {
        if (alive) stop = mount(ref.current!);
      })
      .catch(() => ref.current?.classList.add("fallback"));
    return () => {
      alive = false;
      stop?.();
    };
  }, []);
  return (
    <main className="home">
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
            <a className="pill" href="/viewer">Open a scene</a>
          </div>
        </div>
        <figure>
          <canvas ref={ref} aria-label="Drag to turn the glass snow globe" />
          <figcaption>
            WINTER / DECORATIVE STUDY???DRAG TO TURN
          </figcaption>
        </figure>
      </section>
      <footer>
        From your photos & videos · {cloud ? "Privately stored on AWS" : "Built on this device"}{" "}

      </footer>
    </main>
  );
}
