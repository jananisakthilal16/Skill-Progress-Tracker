document.addEventListener("DOMContentLoaded", () => {
    const modal = document.getElementById("editModal");
    const closeElements = document.querySelectorAll("[data-close-modal]");
    const editButtons = document.querySelectorAll(".edit-skill-btn");

    if (modal) {
        const skillIdInput = document.getElementById("editSkillId");
        const skillNameInput = document.getElementById("editSkillName");
        const categoryInput = document.getElementById("editCategory");
        const progressInput = document.getElementById("editProgress");
        const progressNote = document.getElementById("editProgressNote");

        editButtons.forEach((button) => {
            button.addEventListener("click", () => {
                const isPlaylist = button.dataset.sourceType === "playlist";
                skillIdInput.value = button.dataset.skillId;
                skillNameInput.value = button.dataset.skillName;
                categoryInput.value = button.dataset.category;
                progressInput.value = button.dataset.progress;
                progressInput.disabled = isPlaylist;
                progressInput.required = !isPlaylist;
                progressNote.hidden = !isPlaylist;
                modal.classList.add("open");
                modal.setAttribute("aria-hidden", "false");
            });
        });

        closeElements.forEach((element) => {
            element.addEventListener("click", () => {
                modal.classList.remove("open");
                modal.setAttribute("aria-hidden", "true");
            });
        });
    }

    if (window.dashboardCharts) {
        const {
            historyLabels,
            historyValues,
            videoHistoryLabels,
            videoHistoryValues,
            categoryLabels,
            categoryCounts,
            courseCompareLabels,
            courseCompareValues
        } = window.dashboardCharts;

        const lineCanvas = document.getElementById("progressLineChart");
        if (lineCanvas) {
            new Chart(lineCanvas, {
                type: "line",
                data: {
                    labels: historyLabels.length ? historyLabels : ["No History"],
                    datasets: [{
                        label: "Average Progress",
                        data: historyValues.length ? historyValues : [0],
                        borderColor: "#0f766e",
                        backgroundColor: "rgba(15, 118, 110, 0.18)",
                        tension: 0.35,
                        fill: true,
                        borderWidth: 3,
                        pointRadius: 4
                    }]
                },
                options: {
                    responsive: true,
                    plugins: {
                        legend: { display: false }
                    },
                    scales: {
                        y: {
                            beginAtZero: true,
                            max: 100
                        }
                    }
                }
            });
        }

        const completionCanvas = document.getElementById("videoCompletionChart");
        if (completionCanvas) {
            new Chart(completionCanvas, {
                type: "bar",
                data: {
                    labels: videoHistoryLabels.length ? videoHistoryLabels : ["No Completions"],
                    datasets: [{
                        label: "Videos Completed",
                        data: videoHistoryValues.length ? videoHistoryValues : [0],
                        backgroundColor: ["rgba(234, 88, 12, 0.78)"],
                        borderRadius: 12,
                        maxBarThickness: 42
                    }]
                },
                options: {
                    responsive: true,
                    plugins: {
                        legend: { display: false }
                    },
                    scales: {
                        y: {
                            beginAtZero: true,
                            precision: 0
                        }
                    }
                }
            });
        }

        const compareCanvas = document.getElementById("courseCompareChart");
        if (compareCanvas) {
            new Chart(compareCanvas, {
                type: "bar",
                data: {
                    labels: courseCompareLabels.length ? courseCompareLabels : ["No Courses"],
                    datasets: [{
                        label: "Course Progress",
                        data: courseCompareValues.length ? courseCompareValues : [0],
                        backgroundColor: [
                            "rgba(15, 118, 110, 0.82)",
                            "rgba(20, 184, 166, 0.82)",
                            "rgba(234, 88, 12, 0.82)",
                            "rgba(245, 158, 11, 0.82)",
                            "rgba(56, 189, 248, 0.82)",
                            "rgba(16, 32, 58, 0.82)"
                        ],
                        borderRadius: 12,
                        maxBarThickness: 42
                    }]
                },
                options: {
                    responsive: true,
                    plugins: {
                        legend: { display: false }
                    },
                    scales: {
                        y: {
                            beginAtZero: true,
                            max: 100
                        }
                    }
                }
            });
        }

        const pieCanvas = document.getElementById("skillPieChart");
        if (pieCanvas) {
            new Chart(pieCanvas, {
                type: "pie",
                data: {
                    labels: categoryLabels.length ? categoryLabels : ["No Skills"],
                    datasets: [{
                        data: categoryCounts.length ? categoryCounts : [1],
                        backgroundColor: ["#0f766e", "#14b8a6", "#ea580c", "#f59e0b", "#10203a", "#38bdf8"]
                    }]
                },
                options: {
                    responsive: true,
                    plugins: {
                        legend: {
                            position: "bottom"
                        }
                    }
                }
            });
        }
    }

    if (window.playlistCharts) {
        const {
            progressLabels,
            progressValues,
            completionLabels,
            completionValues
        } = window.playlistCharts;

        const skillProgressCanvas = document.getElementById("skillProgressChart");
        if (skillProgressCanvas) {
            new Chart(skillProgressCanvas, {
                type: "line",
                data: {
                    labels: progressLabels.length ? progressLabels : ["No History"],
                    datasets: [{
                        label: "Playlist Progress",
                        data: progressValues.length ? progressValues : [0],
                        borderColor: "#0f766e",
                        backgroundColor: "rgba(15, 118, 110, 0.18)",
                        tension: 0.35,
                        fill: true,
                        borderWidth: 3,
                        pointRadius: 4
                    }]
                },
                options: {
                    responsive: true,
                    plugins: {
                        legend: { display: false }
                    },
                    scales: {
                        y: {
                            beginAtZero: true,
                            max: 100
                        }
                    }
                }
            });
        }

        const skillCompletionCanvas = document.getElementById("skillCompletionChart");
        if (skillCompletionCanvas) {
            new Chart(skillCompletionCanvas, {
                type: "bar",
                data: {
                    labels: completionLabels.length ? completionLabels : ["No Completions"],
                    datasets: [{
                        label: "Completed Videos",
                        data: completionValues.length ? completionValues : [0],
                        backgroundColor: ["rgba(234, 88, 12, 0.78)"],
                        borderRadius: 12,
                        maxBarThickness: 42
                    }]
                },
                options: {
                    responsive: true,
                    plugins: {
                        legend: { display: false }
                    },
                    scales: {
                        y: {
                            beginAtZero: true,
                            precision: 0
                        }
                    }
                }
            });
        }
    }
});
