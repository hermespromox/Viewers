const path = require('path');
const webpackCommon = require('./../../../.webpack/webpack.base.js');
const SRC_DIR = path.join(__dirname, '../src');
const DIST_DIR = path.join(__dirname, '../dist');

module.exports = (env, argv) =>
  webpackCommon(env, argv, { SRC_DIR, DIST_DIR, ENTRY: { app: `${SRC_DIR}/index.ts` } });
