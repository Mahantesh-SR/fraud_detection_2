document.getElementById("fraudForm").addEventListener("submit", async function(e) {
  e.preventDefault();
  const formData = new FormData(e.target);
  const data = Object.fromEntries(formData.entries());

  for (let key in data) {
    if (!isNaN(data[key])) data[key] = parseFloat(data[key]);
  }

  const res = await fetch("/predict", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data)
  });

  const result = await res.json();
  const resultBox = document.getElementById("result");

  if (result.prediction === 1) {
    resultBox.innerHTML = `🚨 <span class="text-red-600">Fraud Detected</span><br>
      Probability: ${(result.probability * 100).toFixed(2)}%`;
  } else {
    resultBox.innerHTML = `✅ <span class="text-green-600">Not Fraud</span><br>
      Probability: ${(result.probability * 100).toFixed(2)}%`;
  }
});
