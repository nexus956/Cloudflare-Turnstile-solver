const native = require('./cloudflare-challenge-solver.node');

const toSnake = (name) => name.replace(/[A-Z]/g, (letter) => `_${letter.toLowerCase()}`);
const toCamel = (name) => name.replace(/_([a-z])/g, (_, letter) => letter.toUpperCase());

function camelKeys(value) {
  if (Array.isArray(value)) return value.map(camelKeys);
  if (value && typeof value === 'object') {
    return Object.fromEntries(Object.entries(value).map(([name, inner]) => [toCamel(name), camelKeys(inner)]));
  }
  return value;
}

async function solve(url, options = {}) {
  const request = { url };
  for (const [name, value] of Object.entries(options)) {
    if (value !== undefined && value !== null) request[toSnake(name)] = typeof value === 'bigint' ? value.toString() : value;
  }
  return camelKeys(JSON.parse(await native.solve(JSON.stringify(request))));
}

module.exports = { solve };
