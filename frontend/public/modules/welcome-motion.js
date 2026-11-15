const size = 200;
const center = size / 2;
const circle = 2 * Math.PI;
const loopMs = 24000;
const framesPerSecond = 30;
const goldenAngle = Math.PI * (3 - Math.sqrt(5));
const lightColors = [
  { rgb: '255, 255, 255', cutoff: .78 },
  { rgb: '255, 220, 102', cutoff: .87 },
  { rgb: '255, 162, 68', cutoff: .92 },
  { rgb: '132, 215, 255', cutoff: .97 },
  { rgb: '158, 241, 181', cutoff: 1 }
];
const lightLevels = [.23, .34, .46, .6, .74, .87, .96];
const colors = lightColors.flatMap(({ rgb }) =>
  lightLevels.map(alpha => `rgba(${rgb}, ${alpha})`)
);

function cloudParticles() {
  // A fixed seed keeps the same pattern on every open and in reduced-motion mode.
  let seed = 4259;
  const random = () => {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    return seed / 4294967296;
  };
  const count = 5500;
  const particles = Array.from({ length: count }, (_, index) => {
    // Sample the entire sphere, including a softer layer below the surface.
    const y = 1 - 2 * (index + random()) / count;
    const angle = index * goldenAngle + (random() - .5) * .15;
    const ring = Math.sqrt(1 - y * y);
    const x = ring * Math.cos(angle);
    const z = ring * Math.sin(angle);
    return {
      x, y, z,
      fold: 5 * x + 6 * y - 3 * z,
      ripple: -3 * x + 5 * y + 7 * z,
      grain: 11 * x + 4 * y + 6 * z,
      spread: random() ** 2.7,
      dot: .3 + .56 * random() ** 1.9,
      brightness: .5 + .5 * random()
    };
  });
  for (const particle of particles) {
    const pick = random();
    particle.color = lightColors.findIndex(({ cutoff }) => pick < cutoff);
  }
  return particles;
}

export function mountWelcomeMotion(canvas) {
  const ctx = canvas.getContext('2d');
  if (!ctx) return;

  const density = Math.min(window.devicePixelRatio || 1, 2);
  canvas.width = Math.round(size * density);
  canvas.height = canvas.width;
  ctx.scale(canvas.width / size, canvas.height / size);

  const particles = cloudParticles();
  const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
  let visible = false;
  let covered = false;
  let frame = 0;
  let startedAt = 0;
  let paintedFrame = -1;

  function paint(phase) {
    ctx.clearRect(0, 0, size, size);
    const tones = colors.map(() => new Path2D());

    const rotation = phase + .4;
    const cos = Math.cos(rotation);
    const sin = Math.sin(rotation);
    const tilt = .23;
    const tiltCos = Math.cos(tilt);
    const tiltSin = Math.sin(tilt);
    const breath = Math.sin(phase * 2);
    // Transform the light into the cloud's coordinates before shading the folds.
    const lightY = -.56 * tiltCos + .65 * tiltSin;
    const lightZ = .56 * tiltSin + .65 * tiltCos;
    const lightX = -.50 * cos - lightZ * sin;
    const lightDepth = -.50 * sin + lightZ * cos;

    for (const particle of particles) {
      const { x, y, z, fold, ripple, grain, spread, dot, brightness } = particle;
      const foldPhase = fold - phase * 2 + 2.3 * spread;
      const crossing = ripple + phase;
      const crest = Math.sin(foldPhase);
      const softness = Math.sin(crossing);
      const radius = 72 + 10 * crest + 5.2 * softness + 2.1 * Math.sin(grain + phase)
        + 3.8 * breath - spread * (16 + 7 * breath);

      const depthBeforeTilt = z * cos - x * sin;
      const depth = y * tiltSin + depthBeforeTilt * tiltCos;
      const perspective = 1 + .16 * depth;
      const projectedX = center + (x * cos + z * sin) * radius * perspective;
      const projectedY = center + (y * tiltCos - depthBeforeTilt * tiltSin) * radius * perspective;

      // Light grazes the slopes of the folds, leaving softer particles in their valleys.
      const foldSlope = Math.cos(foldPhase);
      const surfaceLight = x * lightX + y * lightY + z * lightDepth - .45 * foldSlope;
      const ridge = (1 + Math.sin(foldPhase + 1.1)) / 2;
      const light = (.18 + .64 * Math.max(0, surfaceLight) + .44 * ridge ** 3)
        * (.82 + .18 * depth) * brightness;
      const level = Math.min(lightLevels.length - 1, Math.floor(light * lightLevels.length));
      const tone = particle.color * lightLevels.length + level;
      const r = dot * perspective * (.92 + light * .3);
      tones[tone].moveTo(projectedX + r, projectedY);
      tones[tone].arc(projectedX, projectedY, r, 0, circle);
    }

    for (let i = 0; i < tones.length; i++) {
      ctx.fillStyle = colors[i];
      ctx.fill(tones[i]);
    }
  }

  function tick(now) {
    const elapsed = now - startedAt;
    const currentFrame = Math.floor(elapsed * framesPerSecond / 1000);
    if (currentFrame !== paintedFrame) {
      paint((elapsed % loopMs) * circle / loopMs);
      paintedFrame = currentFrame;
    }
    frame = requestAnimationFrame(tick);
  }

  function sync() {
    if (visible && !covered && !document.hidden && !reducedMotion.matches) {
      if (frame) return;
      startedAt = performance.now() - loopMs * .13;
      paintedFrame = -1;
      frame = requestAnimationFrame(tick);
    } else {
      cancelAnimationFrame(frame);
      frame = 0;
      if (visible && !covered && reducedMotion.matches) paint(circle * .13);
    }
  }

  paint(circle * .13);
  new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting;
    sync();
  }).observe(canvas);
  reducedMotion.addEventListener('change', sync);
  document.addEventListener('visibilitychange', sync);
  return paused => {
    covered = paused;
    sync();
  };
}
