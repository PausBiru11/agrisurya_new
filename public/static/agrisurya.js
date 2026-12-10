// Memperbarui hasil tanpa memuat ulang halaman. Perhitungan tetap dilakukan Python di server.
(function () {
  "use strict";
  document.documentElement.classList.add("js");
  const form = document.getElementById("isian");
  if (!form) return;

  // data-jika="nama=nilai", "nama!nilai", atau "nama^awalan": tampilkan bagian hanya jika syarat terpenuhi
  function nilai(nama) {
    const el = form.elements[nama];
    if (!el) return "";
    if (el instanceof RadioNodeList) {
      const terpilih = Array.from(el).filter((x) => (x.type === "checkbox" || x.type === "radio") && x.checked);
      if (terpilih.length) return terpilih[terpilih.length - 1].value;
      return el.value || "0";
    }
    return el.value;
  }
  function aturTampilan() {
    form.querySelectorAll("[data-jika]").forEach((el) => {
      const m = el.dataset.jika.match(/^(\w+)([=!^])(.*)$/);
      const v = nilai(m[1]);
      const cocok = m[2] === "=" ? v === m[3] : m[2] === "!" ? v !== m[3] : v.startsWith(m[3]);
      el.hidden = !cocok;
      el.querySelectorAll("input,select").forEach((x) => (x.disabled = !cocok));
    });
  }

  let antrean = null, nomor = 0;
  async function perbarui() {
    aturTampilan();
    if (!form.reportValidity()) return;
    const qs = new URLSearchParams(new FormData(form)).toString();
    const id = ++nomor;
    document.body.classList.add("memuat");
    try {
      const resp = await fetch("/?" + qs, { headers: { "X-Requested-With": "fetch" } });
      const teks = await resp.text();
      if (id !== nomor) return;
      const baru = new DOMParser().parseFromString(teks, "text/html");
      baru.querySelectorAll("[data-hasil]").forEach((el) => {
        const lama = document.querySelector(`[data-hasil="${el.dataset.hasil}"]`);
        if (lama) lama.replaceWith(el);
      });
      history.replaceState(null, "", "/?" + qs);
    } catch (e) {
      console.error("Gagal memperbarui hasil");
    } finally {
      if (id === nomor) document.body.classList.remove("memuat");
    }
  }

  form.addEventListener("change", () => {
    clearTimeout(antrean);
    antrean = setTimeout(perbarui, 150);
  });
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    perbarui();
  });
  aturTampilan();
})();
