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

  document.querySelectorAll(".inline-form").forEach((form) => {
    const status = form.querySelector('select[name="status"]');
    const reason = form.querySelector('input[name="reason"]');
    if (!status || !reason) return;
    const updateReasonRequirement = () => {
      reason.required = status.value === "Rejected";
    };
    status.addEventListener("change", updateReasonRequirement);
    updateReasonRequirement();
  });

  const reportSearch = document.querySelector("[data-report-search]");
  const reportTable = document.querySelector("[data-report-table]");
  if (reportSearch && reportTable) {
    reportSearch.addEventListener("input", () => {
      const query = reportSearch.value.trim().toLowerCase();
      reportTable.querySelectorAll("tbody tr").forEach((row) => {
        row.hidden = !row.textContent.toLowerCase().includes(query);
      });
    });
  }

  const reportFilter = document.querySelector(".report-filter-form");
  if (reportFilter) {
    const period = reportFilter.querySelector('select[name="period"]');
    const dates = reportFilter.querySelectorAll('input[type="date"]');
    const updateDateRequirement = () => {
      dates.forEach((input) => {
        input.required = period.value === "custom";
      });
    };
    period.addEventListener("change", updateDateRequirement);
    updateDateRequirement();
  }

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

document.addEventListener("DOMContentLoaded", () => {
  const assistant = document.querySelector(".ai-assistant");
  if (!assistant) return;
  const launch = assistant.querySelector(".ai-launch");
  const panel = assistant.querySelector(".ai-panel");
  const close = assistant.querySelector(".ai-close");
  const form = assistant.querySelector(".ai-form");
  const input = assistant.querySelector("#ai-input");
  const sendButton = form.querySelector('button[type="submit"]');
  const messages = assistant.querySelector(".ai-messages");
  const reset = assistant.querySelector(".ai-reset");
  let sending = false;
  const conversationStorage = {
    get() {
      try {
        return window.sessionStorage.getItem("lisaAiConversation") || "";
      } catch {
        return "";
      }
    },
    set(value) {
      try {
        window.sessionStorage.setItem("lisaAiConversation", value);
      } catch {
        // Conversation persistence is optional; browser privacy settings may block storage.
      }
    },
    clear() {
      try {
        window.sessionStorage.removeItem("lisaAiConversation");
      } catch {
        // Conversation persistence is optional; browser privacy settings may block storage.
      }
    },
  };
  let conversationId = conversationStorage.get();

  const appendSafeLinks = (container, text) => {
    const urlPattern = /https:\/\/[^\s<>]+/g;
    let cursor = 0;
    for (const match of text.matchAll(urlPattern)) {
      const candidate = match[0].replace(/[),.!?]+$/, "");
      let parsed;
      try {
        parsed = new URL(candidate);
      } catch {
        continue;
      }
      if (
        parsed.protocol !== "https:" ||
        (parsed.origin !== window.location.origin && parsed.hostname !== "res.cloudinary.com")
      ) {
        continue;
      }
      container.appendChild(document.createTextNode(text.slice(cursor, match.index)));
      const link = document.createElement("a");
      link.href = parsed.href;
      link.textContent = candidate;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      container.appendChild(link);
      cursor = match.index + candidate.length;
    }
    container.appendChild(document.createTextNode(text.slice(cursor)));
  };

  const appendMessage = (role, text, actions) => {
    const item = document.createElement("div");
    item.className = `ai-message ai-message-${role}`;
    appendSafeLinks(item, text);
    messages.appendChild(item);
    if (actions && role === "assistant") {
      const actionRow = document.createElement("div");
      actionRow.className = "ai-actions";
      actions.slice(0, 3).forEach((action) => {
        const link = document.createElement("a");
        link.href = action.url;
        link.textContent = action.label;
        actionRow.appendChild(link);
      });
      messages.appendChild(actionRow);
    }
    messages.scrollTop = messages.scrollHeight;
  };

  const welcome = assistant.dataset.aiWelcome || "Hey there! 😊 Welcome to Lisa Apartments. How are you doing today?";
  if (!messages.childElementCount) {
    appendMessage("assistant", welcome);
  }

  launch.addEventListener("click", () => {
    const open = panel.hidden;
    panel.hidden = !open;
    launch.setAttribute("aria-expanded", String(open));
    if (open) input.focus();
  });
  close.addEventListener("click", () => {
    panel.hidden = true;
    launch.setAttribute("aria-expanded", "false");
  });
  reset.addEventListener("click", () => {
    conversationId = "";
    conversationStorage.clear();
    messages.replaceChildren();
    appendMessage("assistant", welcome);
  });
  assistant.querySelectorAll("[data-ai-message]").forEach((chip) => {
    chip.addEventListener("click", () => {
      input.value = chip.dataset.aiMessage;
      form.requestSubmit();
    });
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const message = input.value.trim();
    if (!message || sending) return;
    sending = true;
    sendButton.disabled = true;
    input.value = "";
    appendMessage("customer", message);
    const typing = document.createElement("div");
    typing.className = "ai-typing";
    typing.textContent = "Lisa Assistant is typing...";
    messages.appendChild(typing);
    try {
      const response = await fetch("/api/ai/chat", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({message, conversation_id: conversationId}),
      });
      const data = await response.json();
      typing.remove();
      if (!response.ok) throw new Error(data.error || "Unable to contact the assistant.");
      if (data.conversation_id) {
        conversationId = data.conversation_id;
        conversationStorage.set(conversationId);
      }
      appendMessage("assistant", data.reply, data.actions || []);
    } catch (error) {
      typing.remove();
      const errorMessage = error instanceof Error ? error.message : "Unable to contact the assistant.";
      const contactTip = /contact form/i.test(errorMessage) ? "" : " You can also use the contact form.";
      appendMessage("assistant", errorMessage + contactTip);
    } finally {
      sending = false;
      sendButton.disabled = false;
    }
  });
});
