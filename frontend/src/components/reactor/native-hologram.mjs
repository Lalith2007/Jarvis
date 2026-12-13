import {
  AdditiveBlending, BufferAttribute, BufferGeometry, Camera, Color, Euler, Group, LinearFilter, LineSegments,
  Mesh, PerspectiveCamera, PlaneGeometry, Points, Quaternion, Scene, ShaderMaterial, Vector2, Vector3,
  WebGLRenderer, WebGLRenderTarget,
} from 'three';
import { createReactor } from './hologram.mjs';

const three = {
  AdditiveBlending, BufferAttribute, BufferGeometry, Camera, Color, Euler, Group, LinearFilter, LineSegments,
  Mesh, PerspectiveCamera, PlaneGeometry, Points, Quaternion, Scene, ShaderMaterial, Vector2, Vector3,
  WebGLRenderer, WebGLRenderTarget,
};

export function mountHologram(canvas, stage, onStatus) {
  if (typeof WebGL2RenderingContext === 'undefined') throw new Error('WebGL 2 unavailable');
  return createReactor(three, canvas, stage, { transparent: true, embedded: true, onStatus });
}
