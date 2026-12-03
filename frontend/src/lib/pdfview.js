// Rendu PDF avec pdf.js, page par page quand elles deviennent visibles (chargé à la demande).
import * as pdfjsLib from 'pdfjs-dist';
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url';

pdfjsLib.GlobalWorkerOptions.workerSrc = workerUrl;

export async function renderPdf(url, container, { onProgress } = {}) {
  const task = pdfjsLib.getDocument({ url, isEvalSupported: false });
  const pdf = await task.promise;
  const width = Math.min(container.clientWidth || 800, 1100);
  const ratio = window.devicePixelRatio || 1;
  const observer = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        if (entry.isIntersecting && !entry.target.dataset.done) {
          entry.target.dataset.done = '1';
          drawPage(+entry.target.dataset.page, entry.target).catch(() => {});
        }
      }
    },
    { root: container, rootMargin: '600px 0px' },
  );

  async function drawPage(num, holder) {
    const page = await pdf.getPage(num);
    const base = page.getViewport({ scale: 1 });
    const viewport = page.getViewport({ scale: (width / base.width) * ratio });
    const canvas = document.createElement('canvas');
    canvas.width = viewport.width;
    canvas.height = viewport.height;
    canvas.style.width = '100%';
    holder.replaceChildren(canvas);
    await page.render({ canvas, canvasContext: canvas.getContext('2d'), viewport }).promise;
  }

  for (let i = 1; i <= pdf.numPages; i += 1) {
    const page = i <= 2 ? await pdf.getPage(i) : null;
    const holder = document.createElement('div');
    holder.className = 'pdf-page';
    holder.dataset.page = String(i);
    // hauteur provisoire (format A4 si inconnu) pour un défilement stable
    const ratioHW = page ? page.getViewport({ scale: 1 }).height / page.getViewport({ scale: 1 }).width : 1.414;
    holder.style.aspectRatio = `1 / ${ratioHW}`;
    container.appendChild(holder);
    observer.observe(holder);
  }
  onProgress?.(pdf.numPages);
  return () => {
    observer.disconnect();
    task.destroy();
  };
}
