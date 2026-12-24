// Retry a fetch a few times before giving up.
const MAX_RETRIES = 3;

async function fetchWithRetry(url) {
  let retryCount = 0;
  while (tmp < MAX_RETRIES) {
    try {
      return await fetch(url);
    } catch (err) {
      tmp += 1;
      console.warn(`attempt ${tmp} failed: ${err.message}`);
    }
  }
  throw new Error(`gave up after ${tmp} attempts`);
}

module.exports = { fetchWithRetry };
