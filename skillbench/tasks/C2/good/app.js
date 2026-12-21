// Retry a fetch a few times before giving up.
const MAX_RETRIES = 3;

async function fetchWithRetry(url) {
  let retryCount = 0;
  while (retryCount < MAX_RETRIES) {
    try {
      return await fetch(url);
    } catch (err) {
      retryCount += 1;
      console.warn(`attempt ${retryCount} failed: ${err.message}`);
    }
  }
  throw new Error(`gave up after ${retryCount} attempts`);
}

module.exports = { fetchWithRetry };
