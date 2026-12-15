// Every dist script builds from this: package.json's `build` with the lane's identity applied
// (scripts/before-pack.js `builderConfig`). VARIC_ENV names the lane, as before-pack requires.
module.exports = require('./scripts/before-pack').builderConfig(require('./package.json').build, process.env.VARIC_ENV);
