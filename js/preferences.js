// Save both lists together so an import cannot replace only one of them.
const Preferences = (() => {
  const key = 'arxiv.preferences.v1';

  function normalize(items) {
    if (!Array.isArray(items) || items.some(item => typeof item !== 'string')) {
      throw new TypeError('Expected a list of strings');
    }
    const seen = new Set();
    return items.map(item => item.trim()).filter(item => {
      const id = item.toLowerCase();
      if (!id || seen.has(id)) return false;
      seen.add(id);
      return true;
    });
  }

  function parse({ authors, keywords }) {
    return { authors: normalize(authors), keywords: normalize(keywords) };
  }

  async function defaults() {
    const response = await fetch('assets/preferences.json', { cache: 'no-store' });
    if (!response.ok) throw new Error('Cannot load preferences');
    return parse(await response.json());
  }

  async function load() {
    const saved = localStorage.getItem(key);
    if (saved !== null) return parse(JSON.parse(saved));

    const authors = localStorage.getItem('preferredAuthors');
    const keywords = localStorage.getItem('preferredKeywords');
    const fallback = authors === null || keywords === null ? await defaults() : {};
    return parse({
      authors: authors === null ? fallback.authors : JSON.parse(authors),
      keywords: keywords === null ? fallback.keywords : JSON.parse(keywords)
    });
  }

  function save(value) {
    const clean = parse(value);
    localStorage.setItem(key, JSON.stringify(clean));
    return clean;
  }

  return { key, load, defaults, parse, save, normalize };
})();
