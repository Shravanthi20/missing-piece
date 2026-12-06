import React from "react";

// Code 39: each character is 12 modules (1 = bar, 0 = space), followed by a one-module gap.
const CODE39 = {
  0: "101001101101", 1: "110100101011", 2: "101100101011", 3: "110110010101", 4: "101001101011",
  5: "110100110101", 6: "101100110101", 7: "101001011011", 8: "110100101101", 9: "101100101101",
  A: "110101001011", B: "101101001011", C: "110110100101", D: "101011001011", E: "110101100101",
  F: "101101100101", G: "101010011011", H: "110101001101", I: "101101001101", J: "101011001101",
  K: "110101010011", L: "101101010011", M: "110110101001", N: "101011010011", O: "110101101001",
  P: "101101101001", Q: "101010110011", R: "110101011001", S: "101101011001", T: "101011011001",
  U: "110010101011", V: "100110101011", W: "110011010101", X: "100101101011", Y: "110010110101",
  Z: "100110110101", "-": "100101011011", ".": "110010101101", " ": "100110101101", "*": "100101101101",
};

/** A scannable Code 39 barcode of `value` (letters, digits, "-", "." and spaces), with the text under it. */
export default function Barcode({ value, height = 36, module = 1.4, showText = true, className = "" }) {
  const text = String(value || "").toUpperCase().replace(/[^0-9A-Z. -]/g, "");
  const modules = `*${text}*`
    .split("")
    .map((ch) => CODE39[ch])
    .join("0");
  const bars = [];
  let x = 0;
  for (let i = 0; i < modules.length; ) {
    let j = i;
    while (j < modules.length && modules[j] === modules[i]) j += 1;
    if (modules[i] === "1") bars.push(<rect key={i} x={x * module} y={0} width={(j - i) * module} height={height} />);
    x += j - i;
    i = j;
  }
  const width = x * module;
  return (
    <span className={`barcode ${className}`}>
      <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label={text}>
        {bars}
      </svg>
      {showText && <small className="tnum">{text}</small>}
    </span>
  );
}
