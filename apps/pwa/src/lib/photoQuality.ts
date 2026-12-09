/** Spoken framing guidance for a photographed page: checks a grayscale picture for
 *  darkness, blur and text cut off at an edge. Pure so it can be tested without a
 *  camera; the screen feeds it pixels from a canvas. */
export type PhotoIssue = "dark" | "blurry" | "cutLeft" | "cutRight" | "cutTop" | "cutBottom";

export function photoIssues(
  pixels: Uint8ClampedArray,
  width: number,
  height: number,
): PhotoIssue[] {
  const n = width * height;
  const gray = (i: number) => pixels[i] ?? 0;
  if (n === 0) return ["dark"];
  let sum = 0;
  for (let i = 0; i < n; i++) sum += gray(i);
  const mean = sum / n;
  const issues: PhotoIssue[] = [];
  if (mean < 70) issues.push("dark");
  // Sharpness: variance of a 4-neighbour Laplacian (low = blurry).
  let lsum = 0;
  let lsq = 0;
  let count = 0;
  for (let y = 1; y < height - 1; y += 2) {
    for (let x = 1; x < width - 1; x += 2) {
      const i = y * width + x;
      const l = 4 * gray(i) - gray(i - 1) - gray(i + 1) - gray(i - width) - gray(i + width);
      lsum += l;
      lsq += l * l;
      count++;
    }
  }
  const variance = count ? lsq / count - (lsum / count) ** 2 : 0;
  if (variance < 60) issues.push("blurry");
  // Ink (clearly darker than the page) touching an edge means text is cut off there.
  const ink = (i: number) => gray(i) < mean - 60;
  const edgeInk = (cells: number[]) => cells.filter(ink).length / Math.max(cells.length, 1);
  const col = (x: number) => Array.from({ length: height }, (_, y) => y * width + x);
  const row = (y: number) => Array.from({ length: width }, (_, x) => y * width + x);
  const band = (f: (k: number) => number[], ks: number[]) => ks.flatMap(f);
  const m = 2;
  if (edgeInk(band(col, [0, 1, m])) > 0.02) issues.push("cutLeft");
  if (edgeInk(band(col, [width - 1, width - 2, width - 1 - m])) > 0.02) issues.push("cutRight");
  if (edgeInk(band(row, [0, 1, m])) > 0.02) issues.push("cutTop");
  if (edgeInk(band(row, [height - 1, height - 2, height - 1 - m])) > 0.02) issues.push("cutBottom");
  return issues;
}
