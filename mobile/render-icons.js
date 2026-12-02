// Renders assets/*.svg to 1024 px PNGs (and the splash to 2732 px) for @capacitor/assets.
const { Resvg } = require("@resvg/resvg-js");
const fs = require("fs");
for (const [name, size] of [["icon-only", 1024], ["icon-foreground", 1024], ["icon-background", 1024], ["splash", 2732], ["splash-dark", 2732]]) {
  const svg = fs.readFileSync(`assets/${name === "splash-dark" ? "splash" : name}.svg`, "utf8");
  const png = new Resvg(svg, { fitTo: { mode: "width", value: size } }).render().asPng();
  fs.writeFileSync(`assets/${name}.png`, png);
  console.log(name, png.length);
}
