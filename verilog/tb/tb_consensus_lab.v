`timescale 1ns/1ps

module tb_consensus_lab;

    parameter IMAGE_ID = 0;

    localparam REAL_POINTS =
        IMAGE_ID == 0 ? 404 :
        IMAGE_ID == 1 ? 389 :
        IMAGE_ID == 2 ? 562 :
        IMAGE_ID == 3 ? 720 :
        IMAGE_ID == 4 ? 755 : 726;

    localparam IMAGE_NAME =
        IMAGE_ID == 0 ? "solidWhiteCurve" :
        IMAGE_ID == 1 ? "solidWhiteRight" :
        IMAGE_ID == 2 ? "solidYellowCurve" :
        IMAGE_ID == 3 ? "solidYellowCurve2" :
        IMAGE_ID == 4 ? "solidYellowLeft" : "whiteCarLaneSwitch";

    localparam VECTOR_DIR =
        IMAGE_ID == 0 ? "../../verilog/tb/vectors/solidWhiteCurve/" :
        IMAGE_ID == 1 ? "../../verilog/tb/vectors/solidWhiteRight/" :
        IMAGE_ID == 2 ? "../../verilog/tb/vectors/solidYellowCurve/" :
        IMAGE_ID == 3 ? "../../verilog/tb/vectors/solidYellowCurve2/" :
        IMAGE_ID == 4 ? "../../verilog/tb/vectors/solidYellowLeft/" :
                        "../../verilog/tb/vectors/whiteCarLaneSwitch/";

    localparam signed [47:0] ONE    = 48'sd4294967296;
    localparam signed [47:0] HALF   = 48'sd2147483648;
    localparam signed [47:0] X_9_5  = 48'sd40802189312;
    localparam signed [47:0] X_10   = 48'sd42949672960;
    localparam signed [47:0] X_10_5 = 48'sd45097156608;
    localparam signed [47:0] X_11   = 48'sd47244640256;
    localparam signed [47:0] X_11_5 = 48'sd49392123904;
    localparam signed [47:0] X_12_5 = 48'sd53687091200;

    reg clk = 1'b0;
    reg clear, start, point_valid, use_samples;
    reg signed [47:0] a, b, c, threshold, x;
    reg signed [15:0] y;
    reg [11:0] point_index, read_index;
    reg [11:0] sample0, sample1, sample2;
    reg [12:0] point_count;

    wire busy, done, is_inlier, read_inlier;
    wire uncertain;
    reg signed [47:0] uncertainty_margin;
    wire [31:0] inlier_count;

    reg [63:0] vector_points [0:REAL_POINTS-1];
    reg [47:0] vector_model [0:3];
    reg expected_reference [0:REAL_POINTS-1];
    reg expected_fixed [0:REAL_POINTS-1];

    integer errors;
    integer i;
    integer reference_count;

    always #5 clk = ~clk;

    consensus_lab dut (
        .clk(clk),
        .clear(clear),
        .a(a),
        .b(b),
        .c(c),
        .threshold(threshold),
        .uncertainty_margin(uncertainty_margin),
        .x(x),
        .y(y),
        .point_valid(point_valid),
        .point_index(point_index),
        .start(start),
        .point_count(point_count),
        .use_samples(use_samples),
        .sample0(sample0),
        .sample1(sample1),
        .sample2(sample2),
        .busy(busy),
        .done(done),
        .uncertain(uncertain),
        .read_index(read_index),
        .read_inlier(read_inlier),
        .inlier_count(inlier_count),
        .is_inlier(is_inlier)
    );

    task load_point;
        input [11:0] index;
        input signed [47:0] point_x;
        input signed [15:0] point_y;
        begin
            @(negedge clk);
            point_index = index;
            x = point_x;
            y = point_y;
            point_valid = 1'b1;

            @(negedge clk);
            point_valid = 1'b0;
        end
    endtask

    task pulse_start;
        begin
            @(negedge clk);
            start = 1'b1;

            @(negedge clk);
            start = 1'b0;
        end
    endtask

    task wait_result;
        input [31:0] expected_count;
        integer cycles;
        begin
            cycles = 0;

            while (done !== 1'b1 && cycles < 42000) begin
                @(negedge clk);
                cycles = cycles + 1;
            end

            if (done !== 1'b1) begin
                errors = errors + 1;
                $display("FALHA: tempo limite esperando done");
                $stop;
            end

            if (busy !== 1'b0 || inlier_count !== expected_count) begin
                errors = errors + 1;
                $display("FALHA: busy=%b inliers=%0d esperado=%0d",
                         busy, inlier_count, expected_count);
            end else begin
                $display("OK: contagem de %0d inliers", inlier_count);
            end
        end
    endtask

    task evaluate;
        input [31:0] expected_count;
        begin
            pulse_start;

            if (point_count != 0 &&
                (busy !== 1'b1 || done !== 1'b0 ||
                 inlier_count !== 32'd0)) begin
                errors = errors + 1;
                $display("FALHA: inicio da avaliacao");
            end

            wait_result(expected_count);
        end
    endtask

    task check_result;
        input [11:0] index;
        input expected;
        begin
            @(negedge clk);
            read_index = index;

            @(posedge clk);
            @(negedge clk);

            if (read_inlier !== expected) begin
                errors = errors + 1;
                $display("FALHA indice=%0d esperado=%b lido=%b",
                         index, expected, read_inlier);
            end
        end
    endtask

    initial begin
        if (IMAGE_ID < 0 || IMAGE_ID > 5) begin
            $display("FALHA: IMAGE_ID deve estar entre 0 e 5");
            $stop;
        end

        uncertainty_margin = 48'sd0;
        errors = 0;
        clear = 1'b1;
        start = 1'b0;
        point_valid = 1'b0;
        use_samples = 1'b0;
        point_index = 12'd0;
        read_index = 12'd0;
        point_count = 13'd5;

        sample0 = 12'd0;
        sample1 = 12'd1;
        sample2 = 12'd3;

        x = 48'sd0;
        y = 16'sd0;
        a = HALF;
        b = -ONE;
        c = X_10_5;
        threshold = ONE;

        @(negedge clk);
        clear = 1'b0;

        $display("TESTE: modelos artificiais");

        load_point(12'd0, X_10_5, 16'sd2);
        load_point(12'd1, X_10,   16'sd2);
        load_point(12'd2, X_11,   16'sd2);
        load_point(12'd3, X_9_5,  16'sd2);
        load_point(12'd4, X_11_5, 16'sd2);

        if (inlier_count !== 32'd0) begin
            errors = errors + 1;
            $display("FALHA: contagem durante carregamento");
        end

        evaluate(3);
        check_result(0, 1'b1);
        check_result(1, 1'b1);
        check_result(2, 1'b1);
        check_result(3, 1'b0);
        check_result(4, 1'b0);

        c = X_11_5;
        evaluate(2);
        check_result(0, 1'b0);
        check_result(1, 1'b0);
        check_result(2, 1'b1);
        check_result(3, 1'b0);
        check_result(4, 1'b1);

        use_samples = 1'b1;
        evaluate(5);
        for (i = 0; i < 5; i = i + 1)
            check_result(i, 1'b1);

        sample0 = 0;
        sample1 = 2;
        sample2 = 4;
        evaluate(3);
        check_result(0, 1'b1);
        check_result(1, 1'b0);
        check_result(2, 1'b1);
        check_result(3, 1'b0);
        check_result(4, 1'b1);

        $display("TESTE: interrupcao e recuperacao");

        pulse_start;
        repeat (2) @(negedge clk);

        if (busy !== 1'b1) begin
            errors = errors + 1;
            $display("FALHA: nao estava ocupado antes de clear");
        end

        clear = 1'b1;
        @(posedge clk);
        @(negedge clk);
        clear = 1'b0;

        repeat (3) @(negedge clk);

        if (busy !== 1'b0 || done !== 1'b0 ||
            inlier_count !== 32'd0) begin
            errors = errors + 1;
            $display("FALHA: controle apos clear");
        end

        c = X_10_5;
        use_samples = 1'b0;
        evaluate(3);
        check_result(0, 1'b1);
        check_result(1, 1'b1);
        check_result(2, 1'b1);
        check_result(3, 1'b0);
        check_result(4, 1'b0);

        $display("TESTE: limites de capacidade");

        point_count = 0;
        evaluate(0);

        point_count = 1;
        evaluate(1);
        check_result(0, 1'b1);

        a = 0;
        b = 0;
        c = X_10_5;

        for (i = 0; i < 4096; i = i + 1) begin
            if (i % 2 == 0)
                load_point(i, X_10_5, i);
            else
                load_point(i, X_12_5, i);
        end

        point_count = 4096;
        evaluate(2048);
        check_result(0,    1'b1);
        check_result(1,    1'b0);
        check_result(4094, 1'b1);
        check_result(4095, 1'b0);

        $display("TESTE: protecao durante busy");

        point_count = 5;
        pulse_start;

        if (busy !== 1'b1) begin
            errors = errors + 1;
            $display("FALHA: teste de protecao nao iniciou");
        end

        c = 0;
        threshold = 0;
        point_count = 1;
        use_samples = 1'b1;
        sample0 = 1;
        sample1 = 2;
        sample2 = 3;

        point_index = 4;
        x = 0;
        y = 0;
        point_valid = 1'b1;
        start = 1'b1;

        @(negedge clk);
        start = 1'b0;
        point_valid = 1'b0;

        wait_result(3);
        check_result(0, 1'b1);
        check_result(1, 1'b0);
        check_result(2, 1'b1);
        check_result(3, 1'b0);
        check_result(4, 1'b1);

        if (dut.points_x[4] !== X_10_5 ||
            dut.points_y[4] !== 16'sd4) begin
            errors = errors + 1;
            $display("FALHA: escrita durante busy");
        end

        point_count = 4097;
        pulse_start;
        repeat (3) @(negedge clk);

        if (busy !== 1'b0 || done !== 1'b1 ||
            inlier_count !== 32'd3) begin
            errors = errors + 1;
            $display("FALHA: comando acima da capacidade");
        end

        $display("TESTE: sinalizacao de incerteza");

        a = 0;
        b = 0;
        c = X_10_5;
        threshold = ONE;
        uncertainty_margin = ONE / 1024;
        use_samples = 1'b0;
        point_count = 3;
        load_point(0, X_10_5, 2);
        load_point(1, X_11_5, 2);
        load_point(2, X_9_5, 2);
        evaluate(1);
        check_result(0, 1'b1);
        check_result(1, 1'b0);
        check_result(2, 1'b0);
        if (uncertain !== 1'b1) begin
            errors = errors + 1;
            $display("FALHA: pontos no limiar nao ativaram uncertain");
        end

        // A amostra e aceita sem comparacao geometrica.
        use_samples = 1'b1;
        sample0 = 0;
        sample1 = 1;
        sample2 = 2;
        evaluate(3);
        if (uncertain !== 1'b0) begin
            errors = errors + 1;
            $display("FALHA: amostra ativou uncertain ou flag nao reiniciou");
        end

        use_samples = 1'b0;
        point_count = 0;
        evaluate(0);
        if (uncertain !== 1'b0) begin
            errors = errors + 1;
            $display("FALHA: conjunto vazio com uncertain");
        end

        // Nao pressupoe uma margem valida para C nos vetores Python.
        uncertainty_margin = 0;

        $display("TESTE: %0s, %0d pontos", IMAGE_NAME, REAL_POINTS);

        $readmemh({VECTOR_DIR, "points.hex"}, vector_points);
        $readmemh({VECTOR_DIR, "model.hex"}, vector_model);
        $readmemh({VECTOR_DIR, "expected_reference.hex"},
                  expected_reference);
        $readmemh({VECTOR_DIR, "expected_fixed.hex"}, expected_fixed);

        // Confere os arquivos antes de usa-los.
        for (i = 0; i < 4; i = i + 1) begin
            if ((^vector_model[i]) === 1'bx) begin
                $display("FALHA: coeficiente ausente ou desconhecido");
                $stop;
            end
        end

        reference_count = 0;

        for (i = 0; i < REAL_POINTS; i = i + 1) begin
            if ((^vector_points[i]) === 1'bx ||
                (expected_reference[i] !== 1'b0 &&
                 expected_reference[i] !== 1'b1) ||
                (expected_fixed[i] !== 1'b0 &&
                 expected_fixed[i] !== 1'b1)) begin
                $display("FALHA: vetor ausente ou desconhecido, indice=%0d",
                         i);
                $stop;
            end

            if (expected_reference[i] !== expected_fixed[i]) begin
                errors = errors + 1;
                $display("FALHA: quantizacao divergente, indice=%0d", i);
            end

            if (expected_reference[i])
                reference_count = reference_count + 1;

            load_point(i, vector_points[i][63:16],
                          vector_points[i][15:0]);
        end

        a = vector_model[0];
        b = vector_model[1];
        c = vector_model[2];
        threshold = vector_model[3];
        point_count = REAL_POINTS;
        use_samples = 1'b0;

        evaluate(reference_count);

        for (i = 0; i < REAL_POINTS; i = i + 1)
            check_result(i, expected_reference[i]);

        $display("Imagem %0s: referencia=%0d, Verilog=%0d",
                 IMAGE_NAME, reference_count, inlier_count);
        $display("Total GERAL de falhas: %0d", errors);
        $stop;
    end

endmodule