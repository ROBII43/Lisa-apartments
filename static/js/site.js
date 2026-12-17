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

  document.querySelectorAll("input[type='password'][data-password-toggle]").forEach((input) => {
    const toggle = document.createElement("button");
    const icon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    const eye = document.createElementNS("http://www.w3.org/2000/svg", "path");
    const pupil = document.createElementNS("http://www.w3.org/2000/svg", "circle");
    const slash = document.createElementNS("http://www.w3.org/2000/svg", "path");

    toggle.type = "button";
    toggle.className = "password-toggle";
    toggle.setAttribute("aria-label", "Show password");
    toggle.setAttribute("aria-pressed", "false");
    icon.setAttribute("viewBox", "0 0 24 24");
    icon.setAttribute("aria-hidden", "true");
    eye.setAttribute("d", "M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7-10-7-10-7Z");
    pupil.setAttribute("cx", "12");
    pupil.setAttribute("cy", "12");
    pupil.setAttribute("r", "3");
    slash.setAttribute("d", "m4 4 16 16");
    slash.classList.add("password-toggle-slash");
    icon.append(eye, pupil, slash);
    toggle.append(icon);
    input.parentElement.append(toggle);

    toggle.addEventListener("click", () => {
      const showPassword = input.type === "password";
      input.type = showPassword ? "text" : "password";
      toggle.setAttribute("aria-label", showPassword ? "Hide password" : "Show password");
      toggle.setAttribute("aria-pressed", String(showPassword));
    });
  });

  const adminDate = document.querySelector("[data-admin-date]");
  if (adminDate) {
    adminDate.textContent = new Intl.DateTimeFormat("en-KE", {
      weekday: "long",
      day: "numeric",
      month: "long",
    }).format(new Date());
  }

  const adminNav = document.querySelector(".admin-nav");
  if (adminNav && "IntersectionObserver" in window) {
    const links = Array.from(adminNav.querySelectorAll('a[href^="#"]'));
    const targets = links
      .map((link) => document.getElementById(link.hash.slice(1)))
      .filter(Boolean);

    if (targets.length) {
      const markCurrentSection = (sectionId) => {
        links.forEach((link) => {
          if (link.hash === `#${sectionId}`) {
            link.setAttribute("aria-current", "location");
          } else {
            link.removeAttribute("aria-current");
          }
        });
      };
      markCurrentSection(targets[0].id);

      const sectionObserver = new IntersectionObserver((entries) => {
        const current = entries
          .filter((entry) => entry.isIntersecting)
          .sort((first, second) => first.boundingClientRect.top - second.boundingClientRect.top)[0];
        if (current) markCurrentSection(current.target.id);
      }, {rootMargin: "-22% 0px -68% 0px"});
      targets.forEach((target) => sectionObserver.observe(target));
    }
  }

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

  document.querySelectorAll("form.admin-edit-form").forEach((form) => {
    const start = form.querySelector('input[name="room_start"]');
    const end = form.querySelector('input[name="room_end"]');
    const total = form.querySelector("[data-room-total]");
    if (!start || !end || !total) return;
    const updateRoomTotal = () => {
      const first = Number(start.value);
      const last = Number(end.value);
      total.textContent = Number.isInteger(first) && Number.isInteger(last) && first >= 1 && last >= first
        ? String(last - first + 1)
        : "0";
    };
    start.addEventListener("input", updateRoomTotal);
    end.addEventListener("input", updateRoomTotal);
    updateRoomTotal();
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

  const checkIn = document.querySelector('input[name="check_in"]');
  const checkOut = document.querySelector('input[name="check_out"]');
  const nairobiToday = checkIn?.min || checkOut?.min || "";
  const stayLength = document.querySelector("#stay-length");

  if (checkIn && checkOut) {
    checkIn.min = nairobiToday;
    checkOut.min = nairobiToday;

    const updateStayLength = () => {
      if (!stayLength) return;
      if (!checkIn.value || !checkOut.value || checkOut.value <= checkIn.value) {
        stayLength.textContent = "Choose your dates to see the length of your stay.";
        return;
      }

      const start = new Date(`${checkIn.value}T00:00:00Z`);
      const end = new Date(`${checkOut.value}T00:00:00Z`);
      const nights = Math.round((end - start) / 86400000);
      stayLength.textContent = `Your stay: ${nights} ${nights === 1 ? "night" : "nights"}.`;
    };

    checkIn.addEventListener("change", () => {
      checkOut.min = checkIn.value || nairobiToday;
      if (checkOut.value && checkOut.value <= checkIn.value) checkOut.value = "";
      updateStayLength();
    });
    checkOut.addEventListener("change", updateStayLength);
  }

  const availabilityStatus = document.querySelector("#availability-status");
  const apartmentSelect = document.querySelector("#apartment-id");
  const guestCount = document.querySelector("#guest-count");
  const roomCount = document.querySelector("#room-count");
  const summaryMessage = document.querySelector("#booking-summary-message");
  if (
    checkIn &&
    checkOut &&
    availabilityStatus &&
    apartmentSelect &&
    guestCount &&
    roomCount
  ) {
    let availabilityTimer;
    const formatCurrency = (amount) => Number(amount).toLocaleString("en-KE", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    });
    const updateBookingSummary = () => {
      const option = apartmentSelect.selectedOptions[0];
      const selected = Boolean(apartmentSelect.value);
      const rooms = Number(roomCount.value);
      const guests = Number(guestCount.value);
      const capacityPerRoom = Number(option?.dataset.capacityPerRoom || 0);
      const rate = Number(option?.dataset.pricePerRoomNight || 0);
      const validRooms = Number.isInteger(rooms) && rooms >= 1 && rooms <= 1000;
      const validGuests = Number.isInteger(guests) && guests >= 1 && guests <= 2000;
      const capacity = validRooms && selected ? capacityPerRoom * rooms : 0;
      const nights = checkIn.value && checkOut.value > checkIn.value
        ? Math.round(
          (new Date(`${checkOut.value}T00:00:00Z`) -
            new Date(`${checkIn.value}T00:00:00Z`)) / 86400000,
        )
        : 0;

      guestCount.max = String(capacity || 2000);
      const capacityError = selected && validRooms && validGuests && guests > capacity;
      guestCount.setCustomValidity(
        capacityError
          ? `This category and room count can accommodate up to ${capacity} guests.`
          : "",
      );

      document.querySelector("#summary-category").textContent =
        selected ? option.textContent.trim() : "Choose a category";
      document.querySelector("#summary-rooms").textContent =
        validRooms ? String(rooms) : "Enter at least 1 room";
      document.querySelector("#summary-guests").textContent =
        validGuests ? String(guests) : "Enter at least 1 guest";
      document.querySelector("#summary-capacity").textContent =
        capacity ? `${capacity} guests` : "—";
      document.querySelector("#summary-dates").textContent =
        checkIn.value && checkOut.value
          ? `${checkIn.value} to ${checkOut.value}`
          : "Choose dates";
      document.querySelector("#summary-nights").textContent =
        nights ? String(nights) : "—";
      document.querySelector("#summary-rate").textContent =
        selected ? `KSh ${formatCurrency(rate)}` : "—";
      document.querySelector("#summary-total").textContent =
        selected && nights && validRooms
          ? `KSh ${formatCurrency(rate * rooms * nights)}`
          : "—";

      let message = "Choose a room category and dates to calculate your estimate.";
      let hasError = false;
      if (selected && !validRooms) {
        message = "Enter a valid number of rooms.";
        hasError = true;
      } else if (selected && !validGuests) {
        message = "Enter at least one guest.";
        hasError = true;
      } else if (capacityError) {
        message = `Capacity exceeded: ${rooms} room(s) can accommodate up to ${capacity} guests.`;
        hasError = true;
      } else if (selected && checkIn.value && checkOut.value <= checkIn.value) {
        message = "Check-out must be later than check-in.";
        hasError = true;
      } else if (selected && nights) {
        message = `Estimate for ${rooms} room(s) and ${nights} night(s); the room rate is charged per room, not per guest.`;
      } else if (selected) {
        message = `Up to ${capacityPerRoom} guest(s) per room. Choose dates to see your total.`;
      }
      summaryMessage.textContent = message;
      summaryMessage.classList.toggle("is-error", hasError);
    };
    const checkAvailability = () => {
      window.clearTimeout(availabilityTimer);
      updateBookingSummary();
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
          guests: guestCount.value,
          rooms: roomCount.value,
        });
        availabilityStatus.textContent = "Checking availability...";
        availabilityStatus.className = "availability-status is-loading";
        try {
          const response = await fetch(`/api/availability?${params}`);
          const data = await response.json();
          if (!response.ok) throw new Error(data.error || "Unable to check availability.");
          if (apartmentSelect.value) {
            const category = [...data.available, ...data.unavailable]
              .find((item) => String(item.id) === apartmentSelect.value);
            const availableRooms = category?.available_room_count || 0;
            if (!category) {
              availabilityStatus.textContent =
                "This room category is no longer available. Reload and choose another category.";
              availabilityStatus.className = "availability-status is-unavailable";
            } else if (!category.guest_capacity_sufficient) {
              availabilityStatus.textContent =
                `These rooms can accommodate up to ${category.total_guest_capacity} guests.`;
              availabilityStatus.className = "availability-status is-unavailable";
            } else if (availableRooms < Number(roomCount.value)) {
              availabilityStatus.textContent =
                `Only ${availableRooms} room(s) are available; ${roomCount.value} requested.`;
              availabilityStatus.className = "availability-status is-unavailable";
            } else {
              availabilityStatus.textContent =
                `${availableRooms} room(s) available for ${data.nights} night(s) · ` +
                `estimated total for ${roomCount.value} room(s) KSh ${formatCurrency(category.estimated_total)}.`;
              availabilityStatus.className = "availability-status is-available";
            }
          } else {
            const choices = data.available.map((category) => {
              const rate = formatCurrency(category.estimated_total);
              return `${category.name}: ${category.available_room_count} available, KSh ${rate} total for ${roomCount.value} room(s)`;
            });
            availabilityStatus.textContent = choices.length
              ? `For ${data.nights} night${data.nights === 1 ? "" : "s"}: ${choices.join(" · ")}.`
              : "No room categories are available for these dates and guest count.";
            availabilityStatus.className = `availability-status ${choices.length ? "is-available" : "is-unavailable"}`;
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
    guestCount.addEventListener("input", checkAvailability);
    guestCount.addEventListener("change", checkAvailability);
    roomCount.addEventListener("input", checkAvailability);
    roomCount.addEventListener("change", checkAvailability);
    updateBookingSummary();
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
