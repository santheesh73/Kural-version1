import { describe, expect, it } from "vitest";
import { photoIssues } from "./photoQuality";

const W = 60;
const H = 80;

/** A white page with sharp black text lines inside a margin. */
function page({ margin = 8, bg = 235, ink = 20 } = {}): Uint8ClampedArray {
  const px = new Uint8ClampedArray(W * H).fill(bg);
  for (let y = margin; y < H - margin; y += 6) {
    for (let x = margin; x < W - margin; x++) if ((x >> 1) % 2 === 0) px[y * W + x] = ink;
  }
  return px;
}

describe("photo framing guidance", () => {
  it("a clear, well-framed page has no issues", () => {
    expect(photoIssues(page(), W, H)).toEqual([]);
  });

  it("a dark picture is dark", () => {
    expect(photoIssues(page({ bg: 40, ink: 5 }), W, H)).toContain("dark");
  });

  it("a flat (blurred) picture is blurry", () => {
    expect(photoIssues(new Uint8ClampedArray(W * H).fill(200), W, H)).toContain("blurry");
  });

  it("text touching an edge says which way to move", () => {
    const px = page();
    for (let y = 0; y < H; y++) px[y * W] = 10; // ink down the left edge
    expect(photoIssues(px, W, H)).toContain("cutLeft");
    const top = page();
    for (let x = 0; x < W; x++) top[x] = 10;
    expect(photoIssues(top, W, H)).toContain("cutTop");
  });

  it("an empty picture is not sent silently", () => {
    expect(photoIssues(new Uint8ClampedArray(0), 0, 0)).toEqual(["dark"]);
  });
});
