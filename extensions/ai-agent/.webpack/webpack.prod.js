const webpack = require('webpack');
const { merge } = require('webpack-merge');
const path = require('path');
const webpackCommon = require('./../../../.webpack/webpack.base.js');
const MiniCssExtractPlugin = require('mini-css-extract-plugin');
const pkg = require('./../package.json');
const ROOT_DIR = path.join(__dirname, '../');
const SRC_DIR = path.join(__dirname, '../src');
const DIST_DIR = path.join(__dirname, '../dist');

module.exports = (env, argv) =>
  merge(webpackCommon(env, argv, { SRC_DIR, DIST_DIR, ENTRY: { app: `${SRC_DIR}/index.ts` } }), {
    optimization: { minimize: true, sideEffects: true },
    output: {
      path: ROOT_DIR,
      library: 'ohif-extension-ai-agent',
      libraryTarget: 'umd',
      filename: pkg.main,
    },
    externals: [/^@ohif/, /^@cornerstonejs/],
    plugins: [
      new webpack.optimize.LimitChunkCountPlugin({ maxChunks: 1 }),
      new MiniCssExtractPlugin({ filename: './dist/ohif-extension-ai-agent.css' }),
    ],
  });
