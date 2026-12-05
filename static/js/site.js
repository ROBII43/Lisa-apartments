document.addEventListener("DOMContentLoaded", () => {
  const menuToggle = document.querySelector(".menu-toggle");
  const navigation = document.querySelector("#main-nav");

  if (menuToggle && navigation) {
    const closeMenu = () => {
      menuToggle.setAttribute("aria-expanded", "false");
      menuToggle.setAttribute("aria-label", "Open navigation");
      navigation.classList.remove("is-open");
    };

    menuToggle.addEventListener("click", () => {
      const isExpanded = menuToggle.getAttribute("aria-expanded") === "true";
      menuToggle.setAttribute("aria-expanded", String(!isExpanded));
      menuToggle.setAttribute("aria-label", isExpanded ? "Open navigation" : "Close navigation");
      navigation.classList.toggle("is-open", !isExpanded);
    });

    navigation.querySelectorAll("a").forEach((link) => link.addEventListener("click", closeMenu));
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") closeMenu();
    });
  }

  document.querySelectorAll("form[data-confirm]").forEach((form) => {
    form.addEventListener("submit", (event) => {
      if (!window.confirm(form.dataset.confirm)) event.preventDefault();
    });
  });

  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  document.querySelectorAll("[data-carousel]").forEach((carousel) => {
    const slides = Array.from(carousel.querySelectorAll(".carousel-slide"));
    const indicators = Array.from(carousel.querySelectorAll("[data-slide-to]"));
    if (slides.length < 2) return;

    let activeIndex = 0;
    let timer;
    const showSlide = (index) => {
      activeIndex = (index + slides.length) % slides.length;
      slides.forEach((slide, slideIndex) => {
        const isActive = slideIndex === activeIndex;
        slide.classList.toggle("is-active", isActive);
        slide.setAttribute("aria-hidden", String(!isActive));
      });
      indicators.forEach((indicator, slideIndex) => {
        const isActive = slideIndex === activeIndex;
        indicator.classList.toggle("is-active", isActive);
        if (isActive) indicator.setAttribute("aria-current", "true");
        else indicator.removeAttribute("aria-current");
      });
    };
    const stop = () => {
      window.clearInterval(timer);
      timer = undefined;
    };
    const start = () => {
      if (reducedMotion || document.hidden || timer) return;
      const interval = Number(carousel.dataset.interval) || 5500;
      timer = window.setInterval(() => showSlide(activeIndex + 1), interval);
    };

    carousel.querySelector("[data-carousel-prev]")?.addEventListener("click", () => {
      showSlide(activeIndex - 1);
    });
    carousel.querySelector("[data-carousel-next]")?.addEventListener("click", () => {
      showSlide(activeIndex + 1);
    });
    indicators.forEach((indicator) => {
      indicator.addEventListener("click", () => {
        showSlide(Number(indicator.dataset.slideTo));
      });
    });
    carousel.addEventListener("mouseenter", stop);
    carousel.addEventListener("mouseleave", start);
    carousel.addEventListener("focusin", stop);
    carousel.addEventListener("focusout", (event) => {
      if (!carousel.contains(event.relatedTarget)) start();
    });
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) stop();
      else start();
    });
    showSlide(0);
    start();
  });

  const today = new Date();
  const localToday = new Date(today.getTime() - today.getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, 10);
  const checkIn = document.querySelector('input[name="check_in"]');
  const checkOut = document.querySelector('input[name="check_out"]');
  const stayLength = document.querySelector("#stay-length");

  if (checkIn && checkOut) {
    checkIn.min = localToday;
    checkOut.min = localToday;

    const updateStayLength = () => {
      if (!stayLength) return;
      if (!checkIn.value || !checkOut.value || checkOut.value <= checkIn.value) {
        stayLength.textContent = "Choose your dates to see the length of your stay.";
        return;
      }

      const start = new Date(`${checkIn.value}T00:00:00`);
      const end = new Date(`${checkOut.value}T00:00:00`);
      const nights = Math.round((end - start) / 86400000);
      stayLength.textContent = `Your stay: ${nights} ${nights === 1 ? "night" : "nights"}.`;
    };

    checkIn.addEventListener("change", () => {
      checkOut.min = checkIn.value || localToday;
      if (checkOut.value && checkOut.value <= checkIn.value) checkOut.value = "";
      updateStayLength();
    });
    checkOut.addEventListener("change", updateStayLength);
  }

  const availabilityStatus = document.querySelector("#availability-status");
  const apartmentSelect = document.querySelector("#apartment-id");
  if (checkIn && checkOut && availabilityStatus && apartmentSelect) {
    let availabilityTimer;
    const checkAvailability = () => {
      window.clearTimeout(availabilityTimer);
      if (!checkIn.value || !checkOut.value) {
        availabilityStatus.textContent = "";
        availabilityStatus.className = "availability-status";
        return;
      }
      availabilityTimer = window.setTimeout(async () => {
        const params = new URLSearchParams({
          check_in: checkIn.value,
          check_out: checkOut.value,
          apartment_id: apartmentSelect.value,
        });
        availabilityStatus.textContent = "Checking availability...";
        availabilityStatus.className = "availability-status is-loading";
        try {
          const response = await fetch(`/api/availability?${params}`);
          const data = await response.json();
          if (!response.ok) throw new Error(data.error || "Unable to check availability.");
          if (apartmentSelect.value) {
            const isAvailable = data.available.some((item) => String(item.id) === apartmentSelect.value);
            availabilityStatus.textContent = isAvailable
              ? "Your selected apartment is available for these dates."
              : "This apartment is unavailable for these dates. Try another apartment.";
            availabilityStatus.className = `availability-status ${isAvailable ? "is-available" : "is-unavailable"}`;
          } else {
            availabilityStatus.textContent = `${data.available.length} apartment${data.available.length === 1 ? "" : "s"} available for ${data.nights} night${data.nights === 1 ? "" : "s"}.`;
            availabilityStatus.className = "availability-status is-available";
          }
        } catch (error) {
          availabilityStatus.textContent = error.message;
          availabilityStatus.className = "availability-status is-unavailable";
        }
      }, 350);
    };
    checkIn.addEventListener("change", checkAvailability);
    checkOut.addEventListener("change", checkAvailability);
    apartmentSelect.addEventListener("change", checkAvailability);
  }
});
