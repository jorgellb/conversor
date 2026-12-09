/**
 * ¿Hay alguna normal de longitud cero? Muchos programas escriben `facet normal 0 0 0` en el STL (el formato deja que
 * el lector las calcule) y three.js las usa tal cual: la malla salía negra, sin luz.
 */
export function hasZeroNormals(normals: ArrayLike<number>): boolean {
  for (let i = 0; i + 2 < normals.length; i += 3) {
    if (normals[i] === 0 && normals[i + 1] === 0 && normals[i + 2] === 0) return true;
  }
  return false;
}
