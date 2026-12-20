import * as T from "three";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import { PLYLoader } from "three/addons/loaders/PLYLoader.js";
import { url, api } from "./api";
export function mount(canvas: HTMLCanvasElement, id?: string) {
  const r = new T.WebGLRenderer({ canvas, antialias: true, alpha: true }),
    scene = new T.Scene(),
    camera = new T.PerspectiveCamera(32, 1, 0.05, 20);
  const pm = new T.PMREMGenerator(r),
    room = new RoomEnvironment(),
    env = pm.fromScene(room, 0.04);
  scene.environment = env.texture;
  room.dispose();
  pm.dispose();
  const group = new T.Group();
  scene.add(group);
  camera.position.set(0, 0.43, 4.45);
  camera.lookAt(0, -0.1, 0);
  const size = () => {
    r.setPixelRatio(Math.min(1.65, devicePixelRatio));
    r.setSize(canvas.clientWidth, canvas.clientHeight, false);
    camera.aspect = canvas.clientWidth / canvas.clientHeight;
    camera.updateProjectionMatrix();
  };
  size();
  const observer = new ResizeObserver(size);
  observer.observe(canvas);
  function object(g: T.BufferGeometry, m: T.Material, y = 0) {
    const a = new T.Mesh(g, m);
    group.add(a);
    a.position.y = y;
    return a;
  }
  const brass = new T.MeshStandardMaterial({
    color: 0xd0a56e,
    roughness: 0.23,
    metalness: 0.91,
  });
  const enamel = new T.MeshStandardMaterial({
    color: 0x0e2338,
    roughness: 0.21,
    metalness: 0.64,
  });
  const ice = new T.MeshStandardMaterial({ color: 0xcde0ec, roughness: 0.78 });
  const key = new T.DirectionalLight(0xffe7bd, 2.2);
  key.position.set(-3, 4, 2);
  scene.add(key);
  const rim = new T.PointLight(0x91ceff, 10);
  rim.position.set(1, 1, -1.5);
  scene.add(rim);
  const lathe = (a: number[][], m: T.Material) =>
    object(
      new T.LatheGeometry(
        a.map(([x, y]) => new T.Vector2(x, y)),
        128,
      ),
      m,
    );
  lathe(
    [
      [0.001, -1.115],
      [0.755, -1.115],
      [0.79, -1.09],
      [0.785, -1.055],
      [0.709, -1.01],
      [0.685, -0.985],
      [0.685, -0.88],
      [0.74, -0.855],
      [0.75, -0.81],
      [0.7, -0.76],
      [0.001, -0.76],
    ],
    enamel,
  );
  for (const [radius, y, tube] of [
    [0.778, -1.09, 0.018],
    [0.763, -1.048, 0.012],
    [0.691, -0.986, 0.009],
    [0.69, -0.895, 0.007],
    [0.729, -0.862, 0.021],
    [0.75, -0.819, 0.012],
    [0.715, -0.775, 0.018],
  ]) {
    object(new T.TorusGeometry(radius, tube, 12, 144), brass, y).rotation.x =
      Math.PI / 2;
  }
  for (let j = 0; j < 96; j++) {
    const a = (j * Math.PI) / 48;
    const d = object(new T.OctahedronGeometry(0.009), brass, -0.94);
    d.position.set(0.69 * Math.sin(a), -0.94, 0.69 * Math.cos(a));
    d.scale.y = j % 4 ? 1 : 3;
  }
  object(new T.SphereGeometry(0.684, 64, 32), ice, -0.745).scale.y = 0.099;
  const glass = new T.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    vertexShader: `
 varying vec3 n;varying vec3 v;
 void main(){vec4 p=modelViewMatrix*vec4(position,1.);v=-p.xyz;n=normalMatrix*normal;gl_Position=projectionMatrix*p;}`,
    fragmentShader: `varying vec3 n;varying vec3 v;
 void main(){vec3 N=normalize(n);float f=pow(1.-max(0.,dot(N,normalize(v))),2.2);
 vec3 a=reflect(-normalize(v),N);float glint=pow(max(0.,dot(a,normalize(vec3(-.8,.9,.16)))),26.);
 float strip=pow(max(0.,dot(a,normalize(vec3(.9,.4,-.35)))),32.);
 float sky=smoothstep(.62,1.,a.y);
 vec3 color=mix(vec3(.26,.49,.74),vec3(.91,.97,1.),f+glint+strip);
 gl_FragColor=vec4(color,.065+f*.9+glint*.4+strip*.36+sky*.15);}`,
  });
  const shell = object(new T.SphereGeometry(1, 120, 80), glass);
  shell.renderOrder = 4;
  const snow = new Float32Array(520 * 3);
  for (let i = 0; i < snow.length; i += 3) {
    const v = new T.Vector3()
      .randomDirection()
      .multiplyScalar(0.96 * Math.cbrt(Math.random()));
    snow.set(v.toArray(), i);
  }
  const g = new T.BufferGeometry();
  g.setAttribute("position", new T.BufferAttribute(snow, 3));
  const flakes = new T.Points(
    g,
    new T.PointsMaterial({
      color: 0xf5fbff,
      size: 0.009,
      opacity: 0.83,
      transparent: true,
      depthWrite: false,
    }),
  );
  group.add(flakes);
  let alive = true;
  if (id)
    void (async () => {
      const [path, response] = await Promise.all([
        api<{ frames: { cameraToWorld: number[] }[] }>(url(id, "/cameras")),
        fetch(url(id, "/scene"), { headers: { Range: "bytes=0-2097151" } }),
      ]);
      if (
        !response.ok ||
        !alive ||
        Number(response.headers.get("content-length")) > 12000000
      )
        return;
      const loader = new PLYLoader();
      loader.setCustomPropertyNameMapping({
        dc: ["f_dc_0", "f_dc_1", "f_dc_2"],
      });
      const raw = await response.arrayBuffer();
      // Brush binary PLY has one fixed-width float record per vertex.
      // Limit the miniature to complete records inside the byte range.
      const prefix = new TextDecoder().decode(raw.slice(0, 65536));
      const end = prefix.indexOf("end_header\n") + 11;
      if (end < 11) return;
      const fields = prefix.slice(0, end).match(/property float /g)?.length;
      if (!fields) return;
      const n = Math.floor((raw.byteLength - end) / (fields * 4));
      const head = new TextEncoder().encode(
        prefix
          .slice(0, end)
          .replace(/element vertex \d+/, "element vertex " + n),
      );
      const model = loader.parse(
        await new Blob([
          head,
          raw.slice(end, end + n * fields * 4),
        ]).arrayBuffer(),
      );
      const p = model.getAttribute("position"),
        dc = model.getAttribute("dc"),
        points = [],
        colors = [];
      const view = new T.Matrix4()
        .fromArray(path.frames[0].cameraToWorld)
        .invert();
      for (let i = 0; i < p.count; i++) {
        const x = new T.Vector3().fromBufferAttribute(p, i).applyMatrix4(view);
        if (x.z >= 0) continue;
        const z = -x.z;
        x.multiplyScalar(1.46 / z);
        x.z = 0.35 - Math.min(1, z / 24);
        x.y -= 0.26;
        if (x.length() > 0.94) continue;
        points.push(...x.toArray());
        for (const a of [dc.getX(i), dc.getY(i), dc.getZ(i)])
          colors.push(Math.pow(Math.max(0, 0.5 + 0.282 * a), 1.65));
      }
      model.dispose();
      if (!alive) return;
      const geometry = new T.BufferGeometry();
      geometry.setAttribute(
        "position",
        new T.Float32BufferAttribute(points, 3),
      );
      geometry.setAttribute("color", new T.Float32BufferAttribute(colors, 3));
      group.add(
        new T.Points(
          geometry,
          new T.PointsMaterial({
            size: 0.034,
            vertexColors: true,
            transparent: true,
            opacity: 0.91,
          }),
        ),
      );
    })().catch(() => {});
  else
    for (let j = -2; j <= 2; j++)
      for (let i = 0; i < 3; i++) {
        const a = object(
          new T.ConeGeometry(0.17 - i * 0.025, 0.36, 10),
          i === 2 ? ice : enamel,
          -0.57 + i * 0.16 + Math.cos(j) * 0.08,
        );
        a.position.x = j * 0.22;
      }
  let prev = 0,
    target = 0,
    x = 0;
  canvas.onpointerdown = (e) => {
    canvas.setPointerCapture(e.pointerId);
    x = e.clientX;
  };
  canvas.onpointermove = (e) => {
    if (canvas.hasPointerCapture(e.pointerId)) {
      target += (e.clientX - x) * 0.009;
      x = e.clientX;
    }
  };
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  r.setAnimationLoop((now) => {
    if (now - prev < 33) return;
    prev = now;
    group.rotation.y +=
      (target +
        (still ? 0 : 0.14 * Math.sin(now * 0.00045)) -
        group.rotation.y) *
      0.1;
    if (!still) {
      for (let i = 0; i < snow.length; i += 3) {
        const h = Math.sqrt(
          Math.max(0, 0.94 - snow[i] ** 2 - snow[i + 2] ** 2),
        );
        snow[i + 1] -= 0.001 + (i % 7) * 0.00036;
        if (snow[i + 1] < -Math.min(h, 0.69)) snow[i + 1] = h;
      }
      g.attributes.position.needsUpdate = true;
    }
    r.render(scene, camera);
  });
  return () => {
    alive = false;
    r.setAnimationLoop(null);
    observer.disconnect();
    group.traverse((o) => {
      if (o instanceof T.Mesh || o instanceof T.Points) {
        o.geometry.dispose();
        o.material.dispose();
      }
    });
    env.dispose();
    r.dispose();
  };
}
