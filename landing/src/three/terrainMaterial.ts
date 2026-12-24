import * as THREE from 'three'
import { REVEAL_GLSL, type SiteUniforms } from './siteUniforms'

const vertexShader = /* glsl */ `
  attribute vec2 aHeight;
  attribute vec4 aNormal;
  attribute vec2 aLight;
  attribute vec4 aMaskA;
  attribute vec4 aMaskB;
  ${REVEAL_GLSL}
  varying vec3 vWorld;
  varying vec2 vNormalXZ;
  varying float vLight;
  varying vec4 vMask;
  varying float vReveal;
  varying float vDepth;

  void main() {
    float r = siteReveal(position.x);
    vec3 p = vec3(position.x, mix(aHeight.x, aHeight.y, r), position.z);
    vWorld = p;
    vNormalXZ = mix(aNormal.xy, aNormal.zw, r);
    vLight = mix(aLight.x, aLight.y, r);
    // Distances to a feature that is absent are large, so clamp before mixing.
    vMask = mix(min(aMaskA, 6.0), min(aMaskB, 6.0), r);
    vReveal = r;
    vec4 mv = modelViewMatrix * vec4(p, 1.0);
    vDepth = -mv.z;
    gl_Position = projectionMatrix * mv;
  }
`

const fragmentShader = /* glsl */ `
  uniform float uTime, uUseScan, uScanX, uScanGlow, uSurface, uGrid, uContour, uDetect, uDetectSand, uDim;
  uniform vec3 uSwath, uBackground, uSun;
  uniform vec2 uFog, uFade;
  uniform sampler2D uNoise;
  varying vec3 vWorld;
  varying vec2 vNormalXZ;
  varying float vLight;
  varying vec4 vMask;
  varying float vReveal;
  varying float vDepth;

  float gridLine(vec2 p, float size, float width) {
    vec2 g = abs(fract(p / size - 0.5) - 0.5) * size;
    vec2 w = fwidth(p) * width;
    vec2 l = 1.0 - smoothstep(vec2(0.0), w, g);
    return max(l.x, l.y);
  }
  float hash(vec2 p) { return fract(sin(dot(p, vec2(41.3, 289.1))) * 45758.5); }

  void main() {
    vec2 p = vWorld.xz;
    float broad = texture2D(uNoise, p * 0.012).b;
    vec3 mid = texture2D(uNoise, p * 0.045 + 0.31).rgb;
    vec3 fine = texture2D(uNoise, p * 0.19 + 0.17).rgb;

    float river = vMask.x + (mid.b - 0.5) * 1.1;
    float pit = vMask.y;
    float sand = vMask.z + (fine.b - 0.5) * 0.5;
    float works = vMask.w + (fine.b - 0.5) * 0.7;

    vec3 n = normalize(vec3(vNormalXZ.x, sqrt(max(0.05, 1.0 - dot(vNormalXZ, vNormalXZ))), vNormalXZ.y));
    float slope = 1.0 - n.y;
    float detail = 0.55 * (1.0 - smoothstep(45.0, 100.0, vDepth));
    n = normalize(n + vec3(mid.r - 0.5, 0.0, mid.g - 0.5) * 0.55 + vec3(fine.r - 0.5, 0.0, fine.g - 0.5) * detail);

    // Natural cover: forest on the hills, worked fields on the plain.
    float wood = smoothstep(0.42, 0.62, broad + (mid.b - 0.5) * 0.5 + smoothstep(2.5, 7.0, vWorld.y) * 0.12);
    vec3 grass = mix(vec3(0.105, 0.098, 0.040), vec3(0.052, 0.078, 0.030), mid.b);
    vec3 forest = mix(vec3(0.012, 0.034, 0.018), vec3(0.028, 0.056, 0.026), fine.b);
    vec3 albedo = mix(grass, forest, wood);

    vec2 fp = mat2(0.94, -0.34, 0.34, 0.94) * p;
    vec2 cell = floor(fp / vec2(3.4, 2.3));
    vec2 inCell = abs(fract(fp / vec2(3.4, 2.3)) - 0.5);
    float tone = hash(cell);
    vec3 crop = mix(vec3(0.135, 0.105, 0.045), vec3(0.045, 0.080, 0.028), step(0.5, tone));
    crop *= 0.7 + 0.5 * fract(tone * 7.3) + 0.12 * sin(fp.x * 9.0);
    crop *= 1.0 - 0.5 * smoothstep(0.455, 0.49, max(inCell.x, inCell.y));
    float farmed = (1.0 - wood) * (1.0 - smoothstep(1.6, 3.0, vWorld.y)) * smoothstep(0.6, 2.2, river) * step(0.25, fract(tone * 3.7));
    albedo = mix(albedo, crop, farmed * 0.85);

    vec3 rock = mix(vec3(0.115, 0.088, 0.066), vec3(0.19, 0.14, 0.10), fine.b);
    albedo = mix(albedo, rock, smoothstep(0.16, 0.42, slope + (mid.b - 0.5) * 0.2));

    // River banks and water.
    vec3 silt = mix(vec3(0.24, 0.175, 0.105), vec3(0.34, 0.255, 0.155), fine.b);
    albedo = mix(albedo, silt, 1.0 - smoothstep(0.25, 1.3, river));
    float water = 1.0 - smoothstep(-0.12, 0.12, river);

    // Disturbed ground: haul road, spoil, pits and sand bars.
    vec3 dirt = mix(vec3(0.27, 0.165, 0.095), vec3(0.36, 0.235, 0.14), fine.b);
    albedo = mix(albedo, dirt, 1.0 - smoothstep(-0.05, 0.45, works));
    water *= smoothstep(-0.1, 0.3, works);
    float inPit = 1.0 - smoothstep(-0.25, 0.35, pit);
    vec3 cut = mix(vec3(0.34, 0.145, 0.065), vec3(0.42, 0.235, 0.125), mid.b);
    cut = mix(cut, vec3(0.20, 0.125, 0.085), smoothstep(0.0, -3.2, vWorld.y));
    cut *= 0.82 + 0.34 * smoothstep(0.12, 0.5, slope) + 0.10 * sin(vWorld.y * 16.0);
    albedo = mix(albedo, cut, inPit);
    float inSand = 1.0 - smoothstep(-0.2, 0.15, sand);
    vec3 bar = mix(vec3(0.42, 0.315, 0.185), vec3(0.56, 0.435, 0.27), fine.b);
    albedo = mix(albedo, bar, inSand);
    water *= 1.0 - inSand;

    float sun = max(dot(n, uSun), 0.0) * mix(0.12, 1.0, vLight);
    vec3 lit = albedo * (vec3(2.9, 2.35, 1.75) * sun + vec3(0.30, 0.44, 0.62) * (0.45 + 0.55 * n.y));

    // Water reads as a dark mirror with a moving glint.
    vec3 view = normalize(cameraPosition - vWorld);
    vec2 flow = texture2D(uNoise, p * 0.10 + vec2(uTime * 0.012, 0.0)).rg + texture2D(uNoise, p * 0.23 - vec2(uTime * 0.02, 0.01)).rg - 1.0;
    vec3 wn = normalize(vec3(flow.x * 0.10, 1.0, flow.y * 0.10));
    float fres = pow(1.0 - max(dot(wn, view), 0.0), 4.0);
    float glint = pow(max(dot(reflect(-uSun, wn), view), 0.0), 140.0);
    vec3 waterColor = mix(vec3(0.010, 0.040, 0.050), vec3(0.09, 0.20, 0.26), fres) + glint * vec3(0.16, 0.15, 0.12);
    lit = mix(lit, waterColor, water);

    // With the surface layer off, the ground becomes a dark survey model.
    vec3 bare = vec3(0.006, 0.020, 0.034) + vec3(0.010, 0.048, 0.062) * sun;
    vec3 color = mix(bare, lit, uSurface) * uDim;

    vec3 teal = vec3(0.0, 0.67, 0.44);
    vec3 cyan = vec3(0.04, 0.50, 0.94);
    float major = gridLine(p, 8.0, 1.4);
    float minor = gridLine(p, 2.0, 1.1) * (1.0 - smoothstep(35.0, 70.0, vDepth));
    float seen = mix(1.0, vReveal, uUseScan);
    color += (teal * major * 0.42 + cyan * minor * 0.10) * uGrid * seen;

    float step_ = 0.7;
    float c = abs(fract(vWorld.y / step_ - 0.5) - 0.5) * step_;
    float contour = 1.0 - smoothstep(0.0, fwidth(vWorld.y) * 1.3 + 1e-4, c);
    contour *= 1.0 - smoothstep(0.35, 1.2, fwidth(vWorld.y) / step_ * 2.0);
    color += teal * contour * uContour * 0.42 * (1.0 - water);

    // Detection fills. Hatching separates them by pattern as well as colour.
    float hatch = smoothstep(0.35, 0.5, abs(fract((p.x + p.y) * 0.85) - 0.5) * 1.0);
    float pitFill = inPit * uDetect * vReveal;
    color = mix(color, vec3(1.0, 0.16, 0.03), pitFill * (0.12 + 0.12 * hatch));
    float dots = 1.0 - smoothstep(0.22, 0.34, length(fract(p * 1.25) - 0.5));
    float sandFill = (1.0 - smoothstep(0.1, 0.5, vMask.z)) * uDetectSand * mix(1.0, vReveal, uUseScan);
    color = mix(color, vec3(1.0, 0.62, 0.05), sandFill * (0.20 + 0.34 * dots));

    // Sensor footprint, its leading line and the fresh data trailing it.
    float across = 1.0 - smoothstep(uSwath.y - 2.0, uSwath.y, abs(p.y - uSwath.z));
    float dx = p.x - uScanX;
    float foot = (1.0 - smoothstep(uSwath.x * 0.55, uSwath.x, abs(dx))) * across;
    float edge = exp(-abs(dx) * 5.0) * across;
    float trail = smoothstep(-15.0, 0.0, dx) * step(dx, 0.0) * across;
    color += uScanGlow * (foot * (lit * 1.5 + teal * 0.10) + edge * vec3(0.35, 1.25, 1.05) + trail * teal * (0.05 + 0.40 * minor + 0.25 * major));

    color = mix(color, uBackground, smoothstep(uFog.x, uFog.y, vDepth) * 0.92);
    float fade = 1.0 - smoothstep(uFade.x, uFade.y, length(p * vec2(1.0, 1.42)));
    gl_FragColor = vec4(mix(uBackground, color, fade), 1.0);
    #include <colorspace_fragment>
  }
`

export const createTerrainMaterial = (uniforms: SiteUniforms) =>
  new THREE.ShaderMaterial({ uniforms: uniforms as unknown as Record<string, THREE.IUniform>, vertexShader, fragmentShader })
