const path = require('path');
const base = require('../../jest.config.base.js');

module.exports = {
  ...base,
  rootDir: '.',
  testMatch: ['<rootDir>/src/**/*.test.ts', '<rootDir>/src/**/*.test.tsx'],
  transform: {
    '^.+\\.[jt]sx?$': ['babel-jest', { configFile: path.resolve(__dirname, '../../babel.config.js') }],
  },
};
